"""SQLite 连接、外键设置与事务。"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.config import DB_PATH, ensure_in_project


def connect(path: Path | str = DB_PATH) -> sqlite3.Connection:
    """打开数据库。文件必须在项目目录内；`:memory:` 表示仅存在于内存。"""
    if path != ":memory:":
        path = ensure_in_project(path)
        path.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None：不让驱动隐式开启事务，统一由 transaction() 控制
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # SQLite 自带的大小写转换只认英文字母，波兰语（如 Ż/ż）需要用 Python 处理
    conn.create_function("casefold", 1, str.casefold, deterministic=True)
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """要么全部写入，要么全部撤销。已在事务中时并入外层事务。"""
    if conn.in_transaction:
        yield
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
