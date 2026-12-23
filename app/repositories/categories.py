"""分类读写。"""

import sqlite3

from app.models import Category, Kind


def _from_row(row: sqlite3.Row) -> Category:
    return Category(
        id=row["id"],
        name=row["name"],
        kind=Kind(row["kind"]),
        is_fixed=bool(row["is_fixed"]),
        is_disabled=bool(row["is_disabled"]),
    )


class CategoryRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, name: str, kind: Kind, is_fixed: bool) -> int:
        cursor = self._conn.execute(
            "INSERT INTO categories (name, kind, is_fixed) VALUES (?, ?, ?)",
            (name, kind.value, int(is_fixed)),
        )
        return cursor.lastrowid

    def get(self, category_id: int) -> Category | None:
        row = self._conn.execute(
            "SELECT * FROM categories WHERE id = ?", (category_id,)
        ).fetchone()
        return None if row is None else _from_row(row)

    def find(self, name: str, kind: Kind) -> Category | None:
        row = self._conn.execute(
            "SELECT * FROM categories WHERE name = ? AND kind = ?", (name, kind.value)
        ).fetchone()
        return None if row is None else _from_row(row)

    def list_all(self, *, include_disabled: bool = False) -> list[Category]:
        rows = self._conn.execute(
            "SELECT * FROM categories WHERE is_disabled = 0 OR ? ORDER BY id",
            (int(include_disabled),),
        )
        return [_from_row(row) for row in rows]

    def update(self, category_id: int, name: str, is_fixed: bool) -> bool:
        cursor = self._conn.execute(
            "UPDATE categories SET name = ?, is_fixed = ? WHERE id = ?",
            (name, int(is_fixed), category_id),
        )
        return cursor.rowcount == 1

    def set_disabled(self, category_id: int, disabled: bool) -> bool:
        cursor = self._conn.execute(
            "UPDATE categories SET is_disabled = ? WHERE id = ?",
            (int(disabled), category_id),
        )
        return cursor.rowcount == 1

    def is_used(self, category_id: int) -> bool:
        row = self._conn.execute(
            "SELECT EXISTS (SELECT 1 FROM transactions WHERE category_id = ?)",
            (category_id,),
        ).fetchone()
        return bool(row[0])

    def delete(self, category_id: int) -> bool:
        cursor = self._conn.execute(
            "DELETE FROM categories WHERE id = ?", (category_id,)
        )
        return cursor.rowcount == 1
