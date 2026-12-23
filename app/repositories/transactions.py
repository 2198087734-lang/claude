"""账目的增删改查与汇总。"""

import sqlite3
from datetime import datetime
from decimal import Decimal

from app.models import (
    Currency,
    Kind,
    Transaction,
    TransactionData,
    TransactionFilter,
)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _values(data: TransactionData) -> tuple:
    return (
        data.occurred_on,
        data.kind.value,
        data.amount_minor,
        data.currency.value,
        None if data.rate is None else format(data.rate, "f"),
        data.amount_pln,
        data.category_id,
        data.note,
    )


def _from_row(row: sqlite3.Row) -> Transaction:
    data = TransactionData(
        occurred_on=row["occurred_on"],
        kind=Kind(row["kind"]),
        amount_minor=row["amount_minor"],
        currency=Currency(row["currency"]),
        rate=None if row["rate"] is None else Decimal(row["rate"]),
        amount_pln=row["amount_pln"],
        category_id=row["category_id"],
        note=row["note"],
    )
    return Transaction(row["id"], data, row["created_at"], row["updated_at"])


class TransactionRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, data: TransactionData) -> int:
        now = _now()
        cursor = self._conn.execute(
            """
            INSERT INTO transactions
                (occurred_on, kind, amount_minor, currency, rate, amount_pln,
                 category_id, note, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (*_values(data), now, now),
        )
        return cursor.lastrowid

    def get(self, transaction_id: int) -> Transaction | None:
        row = self._conn.execute(
            "SELECT * FROM transactions WHERE id = ?", (transaction_id,)
        ).fetchone()
        return None if row is None else _from_row(row)

    def update(self, transaction_id: int, data: TransactionData) -> bool:
        cursor = self._conn.execute(
            """
            UPDATE transactions
            SET occurred_on = ?, kind = ?, amount_minor = ?, currency = ?, rate = ?,
                amount_pln = ?, category_id = ?, note = ?, updated_at = ?
            WHERE id = ?
            """,
            (*_values(data), _now(), transaction_id),
        )
        return cursor.rowcount == 1

    def delete(self, transaction_id: int) -> bool:
        cursor = self._conn.execute(
            "DELETE FROM transactions WHERE id = ?", (transaction_id,)
        )
        return cursor.rowcount == 1

    def search(self, criteria: TransactionFilter) -> list[Transaction]:
        """同时满足全部条件的账目，新的在前。"""
        # 拼接的只有下面这些固定文字，用户输入一律走参数
        conditions = (
            ("occurred_on >= ?", criteria.start),
            ("occurred_on <= ?", criteria.end),
            ("kind = ?", criteria.kind),
            ("category_id = ?", criteria.category_id),
            ("currency = ?", criteria.currency),
            ("instr(casefold(note), casefold(?)) > 0", criteria.keyword or None),
        )
        active = [(sql, value) for sql, value in conditions if value is not None]
        where = " AND ".join(sql for sql, _ in active) or "1"
        rows = self._conn.execute(
            f"SELECT * FROM transactions WHERE {where} ORDER BY occurred_on DESC, id DESC",
            [value for _, value in active],
        )
        return [_from_row(row) for row in rows]

    def sum_expenses(self, start: str, end: str, *, fixed: bool) -> int:
        """[start, end] 内固定支出或日常支出的 PLN 合计（格罗希）。"""
        return self._conn.execute(
            """
            SELECT COALESCE(SUM(t.amount_pln), 0)
            FROM transactions AS t
            JOIN categories AS c ON c.id = t.category_id
            WHERE t.kind = 'expense' AND c.is_fixed = ? AND t.occurred_on BETWEEN ? AND ?
            """,
            (int(fixed), start, end),
        ).fetchone()[0]

    def totals_by_category(self, start: str, end: str) -> dict[int, int]:
        """[start, end] 内各分类的 PLN 合计（格罗希），没有账目的分类不出现。"""
        rows = self._conn.execute(
            """
            SELECT category_id, SUM(amount_pln) AS total
            FROM transactions
            WHERE occurred_on BETWEEN ? AND ?
            GROUP BY category_id
            """,
            (start, end),
        )
        return {row["category_id"]: row["total"] for row in rows}
