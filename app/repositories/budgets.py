"""月预算与分类预算读写。"""

import sqlite3

from app.models import Budget


class BudgetRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, month: str) -> Budget | None:
        row = self._conn.execute(
            "SELECT month, total, fixed_reserve FROM budgets WHERE month = ?", (month,)
        ).fetchone()
        return None if row is None else Budget(*row)

    def save(self, budget: Budget) -> None:
        self._conn.execute(
            """
            INSERT INTO budgets (month, total, fixed_reserve) VALUES (?, ?, ?)
            ON CONFLICT (month) DO UPDATE
            SET total = excluded.total, fixed_reserve = excluded.fixed_reserve
            """,
            (budget.month, budget.total, budget.fixed_reserve),
        )

    def category_budgets(self, month: str) -> dict[int, int]:
        """{分类 id: 预算金额（格罗希）}"""
        rows = self._conn.execute(
            "SELECT category_id, amount FROM category_budgets WHERE month = ? ORDER BY category_id",
            (month,),
        )
        return {row["category_id"]: row["amount"] for row in rows}

    def save_category_budget(self, month: str, category_id: int, amount: int) -> None:
        self._conn.execute(
            """
            INSERT INTO category_budgets (month, category_id, amount) VALUES (?, ?, ?)
            ON CONFLICT (month, category_id) DO UPDATE SET amount = excluded.amount
            """,
            (month, category_id, amount),
        )

    def delete_category_budget(self, month: str, category_id: int) -> None:
        self._conn.execute(
            "DELETE FROM category_budgets WHERE month = ? AND category_id = ?",
            (month, category_id),
        )
