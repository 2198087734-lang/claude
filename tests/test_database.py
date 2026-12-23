import sqlite3

import pytest

from app.config import ROOT, ensure_in_project
from app.db.connection import connect, transaction
from app.db.schema import DEFAULT_CATEGORIES, MIGRATIONS, initialize, schema_version
from app.services.ledger import LedgerService


def insert(conn, **overrides):
    values = {
        "occurred_on": "2026-04-10",
        "kind": "expense",
        "amount_minor": 100,
        "currency": "PLN",
        "rate": None,
        "amount_pln": 100,
        "category_id": 1,
        "created_at": "x",
        "updated_at": "x",
    } | overrides
    columns, marks = ", ".join(values), ", ".join("?" * len(values))
    conn.execute(
        f"INSERT INTO transactions ({columns}) VALUES ({marks})", tuple(values.values())
    )


def test_initialize_creates_schema_once(conn):
    assert schema_version(conn) == len(MIGRATIONS)
    conn.execute("DELETE FROM categories WHERE name = '娱乐'")
    initialize(conn)  # 再次启动不得恢复用户删掉的默认分类
    count = conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
    assert count == len(DEFAULT_CATEGORIES) - 1


def test_newer_database_is_refused(conn):
    conn.execute("PRAGMA user_version = 99")
    with pytest.raises(RuntimeError, match="比程序新"):
        initialize(conn)


def test_failed_migration_leaves_nothing(monkeypatch):
    broken = (*MIGRATIONS[0], "CREATE TABLE oops (")
    monkeypatch.setattr("app.db.schema.MIGRATIONS", (broken,))
    connection = connect(":memory:")
    with pytest.raises(sqlite3.OperationalError):
        initialize(connection)
    assert schema_version(connection) == 0
    assert connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0
    connection.close()


def test_transaction_rolls_back(conn):
    with pytest.raises(ZeroDivisionError), transaction(conn):
        insert(conn)
        with transaction(conn):  # 内层并入外层，同样被撤销
            insert(conn)
        _ = 1 / 0
    assert not conn.in_transaction
    assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0


@pytest.mark.parametrize(
    "bad",
    [
        {"amount_minor": 0, "amount_pln": 0},
        {"amount_minor": -100, "amount_pln": -100},
        {"amount_minor": 1.5, "amount_pln": 1.5},
        {"amount_pln": 99},  # PLN 账目折合金额必须等于原金额
        {"currency": "CNY"},  # CNY 账目缺少汇率
        {"currency": "EUR"},
        {"kind": "income"},  # 分类 1 是支出分类
        {"category_id": 999},
        {"occurred_on": "2026-02-30"},
        {"occurred_on": "2026-4-1"},
        {"occurred_on": "昨天"},
        {"occurred_on": ""},
    ],
)
def test_database_itself_rejects_bad_rows(conn, bad):
    insert(conn)  # 基准行有效，证明失败确由 bad 引起
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, **bad)


def test_used_category_cannot_be_deleted_by_sql(conn):
    insert(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM categories WHERE id = 1")


def test_data_survives_reopen(tmp_path, entry):
    path = tmp_path / "新目录" / "test.db"
    first = connect(path)
    initialize(first)
    saved = LedgerService(first).add_transaction(entry(note="午饭 żółć"))
    first.close()

    second = connect(path)
    initialize(second)
    assert LedgerService(second).get_transaction(saved.id) == saved
    second.close()


def test_paths_outside_project_are_refused(tmp_path):
    assert ensure_in_project(ROOT / "data" / "x.db") == ROOT / "data" / "x.db"
    for outside in (
        ROOT.parent / "x.db",
        ROOT / ".." / "x.db",
        ROOT.with_name(ROOT.name + "2"),
    ):
        with pytest.raises(ValueError, match="项目目录以外"):
            connect(outside)
    link = tmp_path / "link"
    link.symlink_to(ROOT.parent)
    with pytest.raises(ValueError, match="项目目录以外"):
        connect(link / "x.db")
