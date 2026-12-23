"""数据库备份、校验与恢复。一律使用 SQLite 的 backup 接口，不直接复制文件。"""

import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from time import monotonic

from app.config import BACKUP_DIR, DB_PATH, ensure_in_project
from app.db.connection import connect
from app.db.schema import MIGRATIONS, initialize, schema_version

KEEP_DAILY = 30
LOCK_SECONDS = 10


class BackupError(Exception):
    """备份或恢复没有完成；内容是给用户看的中文说明。"""


class DamagedDatabaseError(Exception):
    """数据库文件已损坏。"""


class Reason(StrEnum):
    DAILY = "daily"
    MANUAL = "manual"
    UPGRADE = "upgrade"  # 数据库升级前
    RESTORE = "restore"  # 从备份恢复前
    OTHER = "other"  # 用户自己放进来或改过名的文件


@dataclass(frozen=True, slots=True)
class Backup:
    path: Path
    created_at: datetime
    reason: Reason
    count: int | None  # 账目笔数；None 表示文件无法读取


_NAME = re.compile(r"-(\d{8}-\d{6})(?:-\d+)?-(daily|manual|upgrade|restore)\.db$")
_DAMAGED = "-damaged"


def backup_folder(db_path: Path) -> Path:
    """正式数据库备份到 backups/；测试和试用数据库备份到各自旁边，互不混淆。"""
    db_path = ensure_in_project(db_path)
    if db_path == DB_PATH:
        return ensure_in_project(BACKUP_DIR)
    return db_path.parent / "backups" / db_path.stem


def database_path(conn: sqlite3.Connection) -> Path | None:
    """连接对应的文件；内存数据库返回 None。"""
    name = conn.execute("PRAGMA database_list").fetchone()["file"]
    return Path(name) if name else None


@contextmanager
def _open_readonly(path: Path) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        yield conn


def _copy(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    """整库复制；失败时 target 保持原样。"""
    deadline = monotonic() + LOCK_SECONDS

    def check_time(_status: int, _remaining: int, _total: int) -> None:
        # 文件被占用时 Python 会无限重试，这里限时，避免程序卡死
        if monotonic() > deadline:
            raise BackupError("账目文件正被另一个程序占用，请关闭后重试")

    source.backup(target, progress=check_time, sleep=0.1)


def check_integrity(conn: sqlite3.Connection) -> None:
    try:
        result = conn.execute("PRAGMA integrity_check(1)").fetchone()[0]
        orphan = conn.execute("PRAGMA foreign_key_check").fetchone()
    except sqlite3.OperationalError:
        raise  # 被占用、无权限等，不代表文件损坏
    except sqlite3.DatabaseError as error:
        raise DamagedDatabaseError(str(error)) from error
    if result != "ok" or orphan is not None:
        raise DamagedDatabaseError(result if result != "ok" else "账目与分类对不上")


def _count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]


def _describe(path: Path) -> Backup:
    created_at = datetime.fromtimestamp(path.stat().st_mtime)
    reason = Reason.OTHER
    if match := _NAME.search(path.name):
        try:
            created_at = datetime.strptime(match[1], "%Y%m%d-%H%M%S")
            reason = Reason(match[2])
        except ValueError:
            pass  # 文件名里的日期不存在，按普通文件处理
    try:
        with _open_readonly(path) as conn:
            count = _count(conn)
    except sqlite3.Error:
        count = None
    return Backup(path, created_at, reason, count)


def list_backups(db_path: Path) -> list[Backup]:
    """全部备份，新的在前；不含移走的损坏文件。"""
    found = [
        _describe(path)
        for path in backup_folder(db_path).glob("*.db")
        if _DAMAGED not in path.name
    ]
    return sorted(found, key=lambda b: (b.created_at, b.path.name), reverse=True)


def _free_path(folder: Path, stem: str, now: datetime, suffix: str) -> Path:
    number = 1
    while True:
        extra = "" if number == 1 else f"-{number}"
        path = folder / f"{stem}-{now:%Y%m%d-%H%M%S}{extra}-{suffix}.db"
        if not path.exists():
            return path
        number += 1


def create_backup(
    conn: sqlite3.Connection, reason: Reason, now: datetime | None = None
) -> Backup:
    """先写临时文件，校验通过后才改成正式名字，不会留下半份备份。"""
    db_path = database_path(conn)
    if db_path is None:
        raise BackupError("内存数据库不能备份")
    folder = backup_folder(db_path)
    now = now or datetime.now()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        final = _free_path(folder, db_path.stem, now, reason.value)
        partial = final.with_suffix(".partial")
        partial.unlink(missing_ok=True)
        try:
            with closing(sqlite3.connect(partial)) as target:
                _copy(conn, target)
            with _open_readonly(partial) as saved:
                check_integrity(saved)
                count = _count(saved)
            os.link(partial, final)  # 目标已存在时报错，不会覆盖
        finally:
            partial.unlink(missing_ok=True)
    except (OSError, sqlite3.Error, DamagedDatabaseError) as error:
        raise BackupError(f"备份没有写入成功：{error}") from error
    return Backup(final, now.replace(microsecond=0), reason, count)


def backup_daily(conn: sqlite3.Connection, now: datetime | None = None) -> bool:
    """当天还没有每日备份时创建一份，并清理过旧的每日备份。返回是否新建。"""
    db_path = database_path(conn)
    if db_path is None:
        return False
    now = now or datetime.now()
    today = f"-{now:%Y%m%d}-"
    folder = backup_folder(db_path)
    if any(today in path.name for path in folder.glob(f"*-{Reason.DAILY}.db")):
        return False
    create_backup(conn, Reason.DAILY, now)
    _prune_daily(db_path)
    return True


def _prune_daily(db_path: Path) -> None:
    """保留最近 30 份每日备份，以及每个月的最后一份；其他类型从不自动删除。"""
    daily = [b for b in list_backups(db_path) if b.reason is Reason.DAILY]
    months = {f"{b.created_at:%Y-%m}" for b in daily[:KEEP_DAILY]}
    for backup in daily[KEEP_DAILY:]:
        month = f"{backup.created_at:%Y-%m}"
        if month in months:
            backup.path.unlink(missing_ok=True)
        months.add(month)


@contextmanager
def _verified(path: Path) -> Iterator[sqlite3.Connection]:
    """把备份读入内存，校验并升级到当前版本；备份文件本身不会被改动。"""
    with closing(connect(":memory:")) as memory, closing(connect(":memory:")) as fresh:
        try:
            with _open_readonly(ensure_in_project(path)) as source:
                _copy(source, memory)
            check_integrity(memory)
            if schema_version(memory) == 0:
                raise BackupError("这份文件不是本程序的备份")
            initialize(memory)
            initialize(fresh)
            if not _tables(fresh) <= _tables(memory):
                raise BackupError("这份文件不是本程序的备份")
        except (sqlite3.Error, DamagedDatabaseError) as error:
            raise BackupError(f"这份备份已损坏或无法读取：{error}") from error
        except RuntimeError as error:
            raise BackupError(str(error)) from error
        yield memory


def _tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    return {row["name"] for row in rows}


def restore(conn: sqlite3.Connection, path: Path) -> Backup:
    """用备份替换当前账本；先校验，再把当前账本另存一份并返回它。"""
    with _verified(path) as checked:
        safety = create_backup(conn, Reason.RESTORE)
        _replace(checked, conn)
    return safety


def restore_file(db_path: Path, path: Path) -> None:
    """启动时账本丢失或损坏的恢复；损坏的文件移到备份目录，不删除。"""
    with _verified(path) as checked:
        try:
            if db_path.exists():
                folder = backup_folder(db_path)
                folder.mkdir(parents=True, exist_ok=True)
                kept = _free_path(folder, db_path.stem, datetime.now(), _DAMAGED[1:])
                journal = db_path.with_name(f"{db_path.name}-journal")
                if journal.exists():  # 属于旧文件，不能留给恢复后的新文件
                    journal.rename(kept.with_name(f"{kept.name}-journal"))
                db_path.rename(kept)
            with closing(connect(db_path)) as conn:
                _replace(checked, conn)
        except OSError as error:
            raise BackupError(f"恢复没有完成：{error}") from error


def _replace(checked: sqlite3.Connection, conn: sqlite3.Connection) -> None:
    try:
        _copy(checked, conn)
    except sqlite3.Error as error:
        raise BackupError(f"恢复没有完成：{error}") from error


def is_missing(db_path: Path) -> bool:
    return not db_path.exists() or db_path.stat().st_size == 0


def open_database(db_path: Path) -> sqlite3.Connection:
    """打开数据库：检查是否损坏，需要升级时先备份再升级。"""
    conn = connect(db_path)
    try:
        check_integrity(conn)
        if 0 < schema_version(conn) < len(MIGRATIONS):
            create_backup(conn, Reason.UPGRADE)
        initialize(conn)
    except BaseException:
        conn.close()
        raise
    return conn
