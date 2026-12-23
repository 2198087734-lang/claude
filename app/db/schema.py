"""建表、默认分类、版本升级。版本号存放在 PRAGMA user_version。"""

import sqlite3

from app.db.connection import transaction

_V1 = (
    """
    CREATE TABLE categories (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL CHECK (length(trim(name)) > 0),
        kind        TEXT NOT NULL CHECK (kind IN ('income', 'expense')),
        is_fixed    INTEGER NOT NULL DEFAULT 0 CHECK (is_fixed IN (0, 1)),
        is_disabled INTEGER NOT NULL DEFAULT 0 CHECK (is_disabled IN (0, 1)),
        UNIQUE (kind, name),
        UNIQUE (id, kind),
        CHECK (is_fixed = 0 OR kind = 'expense')
    ) STRICT
    """,
    # 复合外键 (category_id, kind) 保证账目的收支类型与分类一致
    """
    CREATE TABLE transactions (
        id           INTEGER PRIMARY KEY,
        occurred_on  TEXT NOT NULL
                     CHECK (date(occurred_on) IS NOT NULL AND date(occurred_on) = occurred_on),
        kind         TEXT NOT NULL CHECK (kind IN ('income', 'expense')),
        amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
        currency     TEXT NOT NULL CHECK (currency IN ('PLN', 'CNY')),
        rate         TEXT,
        amount_pln   INTEGER NOT NULL CHECK (amount_pln >= 0),
        category_id  INTEGER NOT NULL,
        note         TEXT NOT NULL DEFAULT '',
        created_at   TEXT NOT NULL,
        updated_at   TEXT NOT NULL,
        FOREIGN KEY (category_id, kind) REFERENCES categories (id, kind) ON DELETE RESTRICT,
        CHECK (currency <> 'CNY' OR rate IS NOT NULL),
        CHECK (currency <> 'PLN' OR amount_pln = amount_minor)
    ) STRICT
    """,
    "CREATE INDEX idx_transactions_date ON transactions (occurred_on)",
    "CREATE INDEX idx_transactions_category ON transactions (category_id, kind)",
    """
    CREATE TABLE budgets (
        month         TEXT PRIMARY KEY
                      CHECK (month GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
                             AND substr(month, 6) BETWEEN '01' AND '12'),
        total         INTEGER NOT NULL CHECK (total > 0),
        fixed_reserve INTEGER NOT NULL CHECK (fixed_reserve BETWEEN 0 AND total)
    ) STRICT
    """,
    """
    CREATE TABLE category_budgets (
        month       TEXT NOT NULL REFERENCES budgets (month) ON DELETE CASCADE,
        category_id INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE,
        amount      INTEGER NOT NULL CHECK (amount > 0),
        PRIMARY KEY (month, category_id)
    ) STRICT
    """,
    "CREATE INDEX idx_category_budgets_category ON category_budgets (category_id)",
    "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT",
)

# 第 n 项把数据库从版本 n 升级到 n+1；已发布的条目不得修改，只能追加。
# 升级前的自动备份由 app/db/backup.py 的 open_database 负责。
MIGRATIONS: tuple[tuple[str, ...], ...] = (_V1,)

# (名称, 收支类型, 是否固定支出)
DEFAULT_CATEGORIES = (
    ("餐饮", "expense", 0),
    ("日用品", "expense", 0),
    ("交通", "expense", 0),
    ("学习", "expense", 0),
    ("医疗", "expense", 0),
    ("服饰", "expense", 0),
    ("娱乐", "expense", 0),
    ("手续费", "expense", 0),
    ("其他支出", "expense", 0),
    ("房租", "expense", 1),
    ("水电网费", "expense", 1),
    ("生活费", "income", 0),
    ("奖学金", "income", 0),
    ("工资", "income", 0),
    ("其他收入", "income", 0),
)


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def initialize(conn: sqlite3.Connection) -> None:
    """建表或升级到最新版本；重复调用不会改动已有数据。"""
    with transaction(conn):
        version = schema_version(conn)
        if version > len(MIGRATIONS):
            raise RuntimeError(f"数据库版本 {version} 比程序新，请使用更新的程序打开")
        for target, statements in enumerate(MIGRATIONS[version:], start=version + 1):
            for statement in statements:
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {target}")
        if version == 0:
            conn.executemany(
                "INSERT INTO categories (name, kind, is_fixed) VALUES (?, ?, ?)",
                DEFAULT_CATEGORIES,
            )
