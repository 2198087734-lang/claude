"""分类、月度和每日统计。与账目列表使用同一个查询，合计必然一致。"""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from app.models import Category, Kind, TransactionFilter
from app.services.ledger import LedgerService


@dataclass(frozen=True, slots=True)
class CategoryTotal:
    category: Category
    amount: int
    share: str  # 占支出合计的比例，如 `12.5%`


@dataclass(frozen=True, slots=True)
class MonthTotal:
    month: str  # YYYY-MM
    income: int
    expense: int


@dataclass(frozen=True, slots=True)
class DayTotal:
    day: date
    expense: int


@dataclass(frozen=True, slots=True)
class Report:
    count: int
    income: int
    expense: int
    categories: list[CategoryTotal]  # 仅支出，金额大的在前
    months: list[MonthTotal]  # 连续月份，没有账目的月份为 0
    days: list[DayTotal]  # 连续日期，没有支出的日期为 0

    def rest_of(self, shown: int) -> int:
        """除前 shown 个分类以外的支出合计。"""
        return sum(total.amount for total in self.categories[shown:])


def _percent(part: int, whole: int) -> str:
    """四舍五入到 0.1%，用整数计算。"""
    tenths = (2000 * part + whole) // (2 * whole)
    return f"{tenths // 10}.{tenths % 10}%"


class StatisticsService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._ledger = LedgerService(conn)

    def report(
        self, start: str | None, end: str | None, today: date | None = None
    ) -> Report:
        """[start, end] 内的统计，None 表示不限。today 仅测试时传入。"""
        view = self._ledger.search(TransactionFilter(start=start, end=end))
        if not view.transactions:
            return Report(0, 0, 0, [], [], [])

        by_category: dict[int, int] = defaultdict(int)
        by_month: dict[tuple[str, Kind], int] = defaultdict(int)
        by_day: dict[str, int] = defaultdict(int)
        for row in view.transactions:
            data = row.data
            by_month[data.occurred_on[:7], data.kind] += data.amount_pln
            if data.kind is Kind.EXPENSE:
                by_category[data.category_id] += data.amount_pln
                by_day[data.occurred_on] += data.amount_pln

        # 列表按日期倒序；首尾没有账目的空白日期不画，尤其是还没到的日子
        newest = date.fromisoformat(view.transactions[0].data.occurred_on)
        oldest = date.fromisoformat(view.transactions[-1].data.occurred_on)
        first = oldest.replace(day=1)
        if start is not None:
            first = max(first, date.fromisoformat(start.strip()))
        last = max(newest, today or date.today())
        if end is not None:
            last = min(last, date.fromisoformat(end.strip()))
        days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
        months = dict.fromkeys(f"{day:%Y-%m}" for day in days)

        categories = {
            c.id: c for c in self._ledger.list_categories(include_disabled=True)
        }
        ranked = sorted(by_category.items(), key=lambda item: (-item[1], item[0]))
        return Report(
            count=len(view.transactions),
            income=view.income_pln,
            expense=view.expense_pln,
            categories=[
                CategoryTotal(
                    categories[category_id], amount, _percent(amount, view.expense_pln)
                )
                for category_id, amount in ranked
                if amount
            ],
            months=[
                MonthTotal(m, by_month[m, Kind.INCOME], by_month[m, Kind.EXPENSE])
                for m in months
            ],
            days=[DayTotal(day, by_day[day.isoformat()]) for day in days],
        )
