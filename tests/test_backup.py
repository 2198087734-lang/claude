"""阶段 5：备份、恢复、启动检查和错误说明。全部为虚构数据，写在临时目录。"""

import csv
import sqlite3
from datetime import datetime, timedelta

import pytest
from PySide6.QtWidgets import QApplication

import main as program
from app import config
from app.config import find_project
from app.db import backup as store
from app.db.backup import BackupError, DamagedDatabaseError, Reason
from app.db.connection import connect
from app.db.schema import MIGRATIONS, initialize, schema_version
from app.models import TransactionFilter
from app.services import csv_export
from app.services.backup import BackupService
from app.services.budget import BudgetService
from app.services.csv_export import CsvExportService, Separator
from app.services.ledger import LedgerService
from app.services.statistics import StatisticsService
from app.ui import main_window, settings_page
from app.ui.main_window import MainWindow
from app.ui.restore_dialog import RestoreDialog


@pytest.fixture
def path(tmp_path):
    return tmp_path / "finance.db"


@pytest.fixture
def conn(path):
    """覆盖公共夹具：备份需要真实文件。ledger、entry 等随之使用它。"""
    connection = store.open_database(path)
    yield connection
    connection.close()


def dump(conn):
    """数据库的全部内容，用来判断恢复是否完整。"""
    return list(conn.iterdump()), schema_version(conn)


@pytest.fixture
def filled(ledger, budgets, category_id, entry):
    ledger.set_rate("1.90")
    ledger.add_category("宠物 żółć", "expense")
    ledger.add_transaction(entry(note="午饭"))
    ledger.add_transaction(entry("学习", amount="100", currency="CNY"))
    budgets.set_budget("2026-04", "3000", "1500")
    budgets.set_category_budget("2026-04", category_id("餐饮"), "600")


def damage(path):
    """破坏中间的数据页，文件头保持正常。"""
    data = bytearray(path.read_bytes())
    data[4096:-4096] = b"\xff" * (len(data) - 8192)
    path.write_bytes(data)


# ---- 备份 ----


def test_backup_is_complete_copy(conn, filled, path):
    saved = store.create_backup(conn, Reason.MANUAL, datetime(2026, 4, 10, 9, 30))
    assert (
        saved.path == path.parent / "backups/finance/finance-20260410-093000-manual.db"
    )
    with store._open_readonly(saved.path) as copy:
        assert dump(copy) == dump(conn)
    assert store.list_backups(path) == [saved]
    assert saved.count == 2


def test_backups_never_overwrite(conn, path):
    now = datetime(2026, 4, 10, 9, 30)
    saved = {store.create_backup(conn, Reason.MANUAL, now).path for _ in range(3)}
    assert len(saved) == len(store.list_backups(path)) == 3


def test_formal_database_uses_project_folder():
    assert store.backup_folder(config.DB_PATH) == config.BACKUP_DIR
    with pytest.raises(ValueError, match="项目目录以外"):
        store.backup_folder(config.ROOT.parent / "x.db")


def test_daily_backup_once_per_day(conn, path):
    morning = datetime(2026, 4, 10, 8)
    store.create_backup(conn, Reason.MANUAL, morning)  # 手动备份不顶替每日备份
    assert store.backup_daily(conn, morning)
    assert not store.backup_daily(conn, morning + timedelta(hours=15))
    assert store.backup_daily(conn, morning + timedelta(days=1))
    assert len(store.list_backups(path)) == 3


def test_old_daily_backups_are_pruned(conn, path):
    first = datetime(2026, 1, 1, 8)
    kept = store.create_backup(conn, Reason.MANUAL, first).path
    for day in range(120):  # 1 月 1 日至 4 月 30 日
        store.backup_daily(conn, first + timedelta(days=day))
    backups = store.list_backups(path)
    daily = [f"{b.created_at:%m-%d}" for b in backups if b.reason is Reason.DAILY]
    assert daily[:30] == [f"04-{day:02}" for day in range(30, 0, -1)]
    assert daily[30:] == ["03-31", "02-28", "01-31"]
    assert kept.exists()  # 手动备份从不自动删除


def test_failed_backup_leaves_nothing(conn, path, monkeypatch):
    def fail(_conn):
        raise DamagedDatabaseError("校验不通过")

    monkeypatch.setattr(store, "check_integrity", fail)
    with pytest.raises(BackupError, match="没有写入成功"):
        store.create_backup(conn, Reason.MANUAL)
    assert list(store.backup_folder(path).iterdir()) == []


def test_backup_reports_unwritable_folder(conn, path):
    (path.parent / "backups").write_text("占用了文件夹的名字")
    with pytest.raises(BackupError, match="没有写入成功"):
        store.create_backup(conn, Reason.MANUAL)


def test_busy_database_does_not_hang(conn, path, monkeypatch):
    monkeypatch.setattr(store, "LOCK_SECONDS", 0.2)
    conn.execute("PRAGMA busy_timeout = 10")
    other = sqlite3.connect(path, isolation_level=None)
    other.execute("BEGIN EXCLUSIVE")
    with pytest.raises(BackupError, match="占用|locked"):
        store.create_backup(conn, Reason.MANUAL)
    other.close()


# ---- 恢复 ----


def test_restore_replaces_everything_and_can_be_undone(
    conn, filled, ledger, budgets, entry, path
):
    before = dump(conn)
    saved = store.create_backup(conn, Reason.MANUAL)
    ledger.set_rate("2.50")
    ledger.add_transaction(entry(note="备份之后"))
    budgets.set_budget("2026-04", "9999", "0")
    changed = dump(conn)

    safety = store.restore(conn, saved.path)
    assert dump(conn) == before
    assert safety.reason is Reason.RESTORE and safety.count == 3
    ledger.add_transaction(entry())  # 恢复后仍可正常记账
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    store.restore(conn, safety.path)
    assert dump(conn) == changed


def test_bad_backups_are_refused(conn, filled, path):
    good = store.create_backup(conn, Reason.MANUAL).path
    before = dump(conn)
    folder = good.parent
    (folder / "文字.db").write_bytes(b"not a database" * 100)
    (folder / "空.db").write_bytes(b"")
    (folder / "破损.db").write_bytes(good.read_bytes())
    damage(folder / "破损.db")
    with sqlite3.connect(folder / "别的程序.db") as other:
        other.execute("CREATE TABLE transactions (id)")
        other.execute("PRAGMA user_version = 1")
    other.close()
    with sqlite3.connect(folder / "太新.db") as newer:
        conn.backup(newer)
        newer.execute("PRAGMA user_version = 99")
    newer.close()
    for name in ("文字", "空", "破损", "别的程序", "太新"):
        with pytest.raises(BackupError):
            store.restore(conn, folder / f"{name}.db")
    assert dump(conn) == before
    # 校验在前：被拒绝的恢复不会产生多余的“恢复前”备份
    assert not [b for b in store.list_backups(path) if b.reason is Reason.RESTORE]
    counts = {b.path.stem: b.count for b in store.list_backups(path)}
    assert counts["文字"] is None and counts["空"] is None


def test_interrupted_restore_keeps_current_ledger(conn, filled, monkeypatch):
    saved = store.create_backup(conn, Reason.MANUAL)
    conn.execute("UPDATE transactions SET note = '最新'")
    before = dump(conn)
    real, calls = store._copy, []

    def fail_last(source, target):
        calls.append(target)
        if target is conn:
            raise sqlite3.OperationalError("disk full")
        real(source, target)

    monkeypatch.setattr(store, "_copy", fail_last)
    with pytest.raises(BackupError, match="没有完成"):
        store.restore(conn, saved.path)
    assert calls[-1] is conn and dump(conn) == before


# ---- 升级 ----

UPGRADE = (*MIGRATIONS, ("ALTER TABLE settings ADD COLUMN extra TEXT",))


def test_upgrade_backs_up_first(conn, filled, path, monkeypatch):
    before = dump(conn)
    conn.close()
    monkeypatch.setattr(store, "MIGRATIONS", UPGRADE)
    monkeypatch.setattr("app.db.schema.MIGRATIONS", UPGRADE)
    upgraded = store.open_database(path)
    assert schema_version(upgraded) == len(MIGRATIONS) + 1
    [saved] = store.list_backups(path)
    assert saved.reason is Reason.UPGRADE
    with store._open_readonly(saved.path) as copy:
        assert dump(copy) == before
    # 旧版本的备份恢复时自动升级，备份文件本身不变
    original = saved.path.read_bytes()
    store.restore(upgraded, saved.path)
    assert schema_version(upgraded) == len(MIGRATIONS) + 1
    assert saved.path.read_bytes() == original
    upgraded.close()


def test_upgrade_stops_when_backup_fails(conn, path, monkeypatch):
    conn.close()
    monkeypatch.setattr(store, "MIGRATIONS", UPGRADE)
    monkeypatch.setattr("app.db.schema.MIGRATIONS", UPGRADE)
    (path.parent / "backups").write_text("占用了文件夹的名字")
    with pytest.raises(BackupError):
        store.open_database(path)
    unchanged = connect(path)
    assert schema_version(unchanged) == len(MIGRATIONS)
    unchanged.close()


# ---- 启动 ----


@pytest.fixture
def start(qtbot, path, monkeypatch):
    """走 main.py 的真实启动过程，弹窗按给定答案处理。"""
    log = {"ask": [], "warn": []}

    def run(answers=(), pick=0, action=None):
        replies = iter(answers)

        def fake_ask(_parent, title, _detail, choices, _cancel):
            log["ask"].append((title, len(choices)))
            return next(replies)

        def fake_exec():
            [window] = [
                w
                for w in QApplication.topLevelWidgets()
                if isinstance(w, MainWindow) and w.isVisible()
            ]
            if action:
                action(window)
            window.close()
            window.deleteLater()
            return 0

        monkeypatch.setattr(program, "ask", fake_ask)
        monkeypatch.setattr(program, "choose_backup", lambda found: found[pick])
        monkeypatch.setattr(program, "warn", lambda *a: log["warn"].append(a[1:]))
        monkeypatch.setattr(program.sys, "excepthook", program.sys.excepthook)
        monkeypatch.setattr(QApplication, "exec", staticmethod(fake_exec))
        return program.main(path)

    run.log = log
    return run


def read(path):
    connection = connect(path)
    try:
        return dump(connection)
    finally:
        connection.close()


def test_deleted_database_is_restored(conn, filled, path, start):
    """验收标准 10：删除测试数据库后，能从备份完整恢复。"""
    before = dump(conn)
    conn.close()
    assert start() == 0  # 第二次启动时自动备份
    assert [b.reason for b in store.list_backups(path)] == [Reason.DAILY]
    path.unlink()
    assert start(answers=[0]) == 0
    assert start.log["ask"] == [("没有找到账目数据库", 2)]
    assert read(path) == before
    assert start.log["warn"] == []


def test_deleted_database_other_choices(conn, filled, path, start):
    store.create_backup(conn, Reason.MANUAL)
    conn.close()
    path.unlink()
    assert start(answers=[None]) == 0  # 退出：不得悄悄建一个空账本
    assert not path.exists()
    assert start(answers=[1]) == 0
    fresh = connect(":memory:")
    initialize(fresh)
    assert read(path) == dump(fresh)
    fresh.close()


def test_damaged_database_is_kept_and_restored(conn, filled, path, start):
    before = dump(conn)
    store.create_backup(conn, Reason.MANUAL)
    conn.close()
    damage(path)
    broken = path.read_bytes()
    with pytest.raises(DamagedDatabaseError):
        store.open_database(path)
    assert start(answers=[None]) == 0
    assert path.read_bytes() == broken
    assert start(answers=[0], pick=-1) == 0
    assert start.log["ask"][-1] == ("账目数据库已损坏", 1)
    assert read(path) == before
    [kept] = store.backup_folder(path).glob("*-damaged.db")
    assert kept.read_bytes() == broken
    assert kept not in [b.path for b in store.list_backups(path)]


def test_empty_file_counts_as_missing(conn, filled, path, start):
    """文件被清空时，不能悄悄当成新账本。"""
    before = dump(conn)
    store.create_backup(conn, Reason.MANUAL)
    conn.close()
    path.write_bytes(b"")
    assert start(answers=[0]) == 0
    assert start.log["ask"] == [("没有找到账目数据库", 2)]
    assert read(path) == before


def test_readable_but_inconsistent_data_is_detected(conn, filled, path):
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("DELETE FROM categories WHERE name = '餐饮'")
    with pytest.raises(DamagedDatabaseError, match="对不上"):
        store.check_integrity(conn)
    conn.execute("DELETE FROM transactions")
    conn.execute("DELETE FROM category_budgets")
    store.check_integrity(conn)
    # 索引与数据不一致：SQLite 能正常打开，只有完整检查才能发现
    conn.execute("PRAGMA writable_schema = ON")
    conn.execute(
        "UPDATE sqlite_master SET sql = replace(sql, 'occurred_on)', 'note)')"
        " WHERE name = 'idx_transactions_date'"
    )
    conn.execute("PRAGMA writable_schema = OFF")
    conn.close()
    changed = connect(path)
    changed.execute("PRAGMA foreign_keys = OFF")
    changed.execute(
        "INSERT INTO transactions SELECT 1, '2026-04-10', 'expense', 1, 'PLN', NULL,"
        " 1, id, 'a', '', '' FROM categories WHERE kind = 'expense' LIMIT 1"
    )
    changed.execute("PRAGMA writable_schema = ON")
    changed.execute(
        "UPDATE sqlite_master SET sql = replace(sql, 'note)', 'occurred_on)')"
        " WHERE name = 'idx_transactions_date'"
    )
    changed.close()
    with pytest.raises(DamagedDatabaseError, match="index"):
        store.open_database(path)


def test_bad_choice_asks_again(conn, filled, path, start):
    before = dump(conn)
    good = store.create_backup(conn, Reason.MANUAL, datetime(2026, 1, 1)).path
    conn.close()
    (good.parent / "坏.db").write_bytes(b"x" * 5000)
    path.unlink()
    assert start(answers=[0, None]) == 0
    assert start.log["warn"][0][0] == "恢复没有完成"
    assert not path.exists()
    assert start(answers=[0], pick=1) == 0
    assert read(path) == before


def test_locked_is_not_treated_as_damaged(conn, path, start, monkeypatch):
    store.create_backup(conn, Reason.MANUAL)
    conn.execute("BEGIN EXCLUSIVE")
    real = store.connect

    def impatient(target):
        connection = real(target)
        connection.execute("PRAGMA busy_timeout = 10")
        return connection

    monkeypatch.setattr(store, "connect", impatient)
    assert start() == 1
    assert start.log["ask"] == []
    assert "locked" in start.log["warn"][0][1]


def test_failed_daily_backup_does_not_block(conn, path, start):
    conn.close()
    (path.parent / "backups").write_text("占用了文件夹的名字")
    opened = []
    assert start(action=opened.append) == 0
    assert opened and start.log["warn"][0][0] == "今天的自动备份没有成功"


def test_refuses_to_run_outside_project(start, path, monkeypatch):
    monkeypatch.setattr(program, "PROJECT_FOUND", False)
    assert start() == 1
    assert start.log["warn"][0][0] == "找不到项目文件夹"
    assert not path.exists()


def test_find_project(tmp_path):
    inside = tmp_path / "项目/dist/x.app/Contents/MacOS"
    inside.mkdir(parents=True)
    (tmp_path / "项目/app").mkdir()
    (tmp_path / "项目/main.py").touch()
    assert find_project(inside) != tmp_path / "项目"  # 只有一个标记不算
    (tmp_path / "项目/app/config.py").touch()
    assert find_project(inside) == tmp_path / "项目"
    assert find_project(config.ROOT.parent) is None


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("database is locked", "占用"),
        ("attempt to write a readonly database", "只读"),
        ("database or disk is full", "空间不足"),
        ("something new", "意外错误"),
    ],
)
def test_errors_are_explained(message, expected):
    assert expected in program.explain(sqlite3.OperationalError(message))


def test_database_removed_while_running(conn, ledger, entry, path):
    """运行中文件被移走时必须报错，不能假装保存成功。"""
    path.rename(path.with_suffix(".moved"))
    with pytest.raises(sqlite3.OperationalError) as caught:
        ledger.add_transaction(entry())
    assert "移动、删除" in program.explain(caught.value)


# ---- 界面 ----


@pytest.fixture
def window(qtbot, conn):
    created = MainWindow(conn)
    qtbot.addWidget(created)
    created.show()
    return created


def test_settings_backup_and_restore(window, ledger, entry, monkeypatch, path):
    page = window.settings
    window.open_page(page)
    assert page.backup_status.text() == "还没有备份"
    assert not page.restore_button.isEnabled()
    ledger.set_rate("1.90")
    page.backup_button.click()
    assert "已备份。共 1 份" in page.backup_status.text()

    ledger.set_rate("2.50")
    ledger.add_transaction(entry())
    asked = []
    monkeypatch.setattr(settings_page, "choose_backup", lambda found, _p: found[0])
    monkeypatch.setattr(settings_page, "confirm", lambda *_a: bool(asked))
    page.restore_button.click()  # 没有确认时不恢复
    assert ledger.search(TransactionFilter()).transactions
    asked.append(True)
    page.restore_button.click()
    assert not ledger.search(TransactionFilter()).transactions
    assert page.rate.text() == "1.90"
    assert "已恢复。共 2 份" in page.backup_status.text()

    def fail():
        raise BackupError("磁盘已满")

    monkeypatch.setattr(page._backups, "backup_now", fail)
    page.backup_button.click()
    assert page.backup_error.isVisible() and page.backup_error.text() == "磁盘已满"


def test_restore_dialog(qtbot, conn, path):
    store.create_backup(conn, Reason.MANUAL, datetime(2026, 1, 1))
    (store.backup_folder(path) / "坏.db").write_bytes(b"x" * 5000)
    dialog = RestoreDialog(store.list_backups(path))
    qtbot.addWidget(dialog)
    assert dialog.table.item(0, 2).text() == "无法读取"
    assert dialog._selected().created_at == datetime(2026, 1, 1)  # 跳过坏文件
    dialog.table.selectRow(0)
    assert not dialog.restore_button.isEnabled()
    dialog.table.selectRow(1)
    dialog.restore_button.click()
    assert dialog.chosen.count == 0


def test_backup_after_midnight(window, path, monkeypatch):
    window.check_date()
    assert store.list_backups(path) == []
    window._today -= timedelta(days=1)
    window.check_date()
    assert [b.reason for b in store.list_backups(path)] == [Reason.DAILY]

    def fail():
        raise BackupError("磁盘已满")

    warnings = []
    monkeypatch.setattr(main_window, "warn", lambda *a: warnings.append(a))
    monkeypatch.setattr(window._backups, "backup_daily", fail)
    window._today -= timedelta(days=1)
    window.check_date()
    window.check_date()
    assert len(warnings) == 1  # 每天只提醒一次


def test_memory_database_has_no_backups():
    memory = connect(":memory:")
    initialize(memory)
    service = BackupService(memory)
    assert (service.folder, service.list_backups(), service.backup_daily()) == (
        None,
        [],
        False,
    )
    memory.close()


# ---- 全流程 ----


def test_whole_journey(path, start, tmp_path, monkeypatch, entry_values):
    """第 9 节第 8 条：设置、记账、预算、统计、导出、备份、丢失、恢复、再记账。"""
    monkeypatch.setattr(csv_export, "EXPORT_DIR", tmp_path / "exports")
    seen = {}

    def first(window):
        conn = window._backups._conn
        ledger, budgets = LedgerService(conn), BudgetService(conn)
        ledger.set_rate("1.90")
        ids = {c.name: c.id for c in ledger.list_categories()}
        for name, amount, currency in (
            ("餐饮", "12,50", "PLN"),
            ("学习", "100", "CNY"),
            ("房租", "1500", "PLN"),
        ):
            ledger.add_transaction(entry_values(ids[name], amount, currency))
        budgets.set_budget("2026-04", "3000", "1500")
        for page in (window.budget, window.statistics, window.transactions):
            window.open_page(page)
        report = StatisticsService(conn).report(None, None)
        exported = CsvExportService(conn).export(TransactionFilter(), Separator.COMMA)
        with exported.path.open(encoding="utf-8-sig", newline="") as file:
            assert len(list(csv.DictReader(file))) == 3
        assert report.expense == exported.expense_pln == 1250 + 5263 + 150000
        window.settings.backup_now()
        seen["content"] = dump(conn)

    def after_restore(window):
        conn = window._backups._conn
        assert dump(conn) == seen["content"]
        ledger = LedgerService(conn)
        ids = {c.name: c.id for c in ledger.list_categories()}
        ledger.add_transaction(entry_values(ids["交通"], "4.40", "PLN"))
        window.open_page(window.statistics)
        seen["count"] = len(ledger.search(TransactionFilter()).transactions)

    assert start(action=first) == 0
    path.unlink()
    assert start(answers=[0], action=after_restore) == 0
    assert seen["count"] == 4 and start.log["warn"] == []


@pytest.fixture
def entry_values():
    from app.models import TransactionInput

    return lambda category, amount, currency: TransactionInput(
        "2026-04-10", "expense", amount, currency, category, ""
    )
