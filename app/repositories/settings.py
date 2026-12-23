"""汇率与其他设置读写（键值对）。"""

import sqlite3
from decimal import Decimal

_RATE_KEY = "rate_cny_per_pln"


class SettingsRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, key: str) -> str | None:
        row = self._conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return None if row is None else row["value"]

    def set(self, key: str, value: str) -> None:
        self._conn.execute(
            """
            INSERT INTO settings (key, value) VALUES (?, ?)
            ON CONFLICT (key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )

    def get_rate(self) -> Decimal | None:
        """当前汇率（1 PLN = x CNY）；尚未设置时返回 None。"""
        value = self.get(_RATE_KEY)
        return None if value is None else Decimal(value)

    def set_rate(self, rate: Decimal) -> None:
        self.set(_RATE_KEY, format(rate, "f"))
