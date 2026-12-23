"""月预算与每日剩余可支配金额。"""

import re
import sqlite3
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from app.db.connection import transaction
from app.models import Budget, Kind, ValidationError
from app.money import format_money, parse_amount
from app.repositories.budgets import BudgetRepository
from app.repositories.categories import CategoryRepository
from app.repositories.transactions import TransactionRepository

_MONTH = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")


class AllowanceStatus(StrEnum):
    NO_BUDGET = "no_budget"
    NORMAL = "normal"
    TODAY_OVERSPENT = "today_overspent"
    MONTH_OVERSPENT = "month_overspent"


@dataclass(frozen=True, slots=True)
class DailyAllowance:
    """首页所需的全部结果，界面只负责显示。未设置预算时金额均为 None。"""

    status: AllowanceStatus
    daily_quota: int | None = None  # 今日额度；本月日常预算已超支时为 0
    available: int | None = None  # 今日剩余可用，不会小于 0
    overspent: int | None = None  # 超支金额，未超支为 0

    @property
    def message(self) -> str:
        match self.status:
            case AllowanceStatus.NO_BUDGET:
                return "尚未设置本月预算，请先设置"
            case AllowanceStatus.MONTH_OVERSPENT:
                return f"本月日常预算已超支 {format_money(self.overspent)}"
            case AllowanceStatus.TODAY_OVERSPENT:
                return f"今日超支 {format_money(self.overspent)}"
            case _:
                return f"今日剩余可用 {format_money(self.available)}"


def calculate_allowance(
    budget: Budget,
    *,
    fixed_actual: int,
    daily_before_today: int,
    daily_today: int,
    today: date,
) -> DailyAllowance:
    """按 CLAUDE.md 第 6 节公式计算。

    今日额度除不尽时向下取整到 0.01 PLN，保证各日额度之和不超过预算。
    """
    pool = budget.total - max(budget.fixed_reserve, fixed_actual)
    left = pool - daily_before_today
    if left < 0:  # 用除法之前的金额判断，避免极小的超支被舍入掩盖
        return DailyAllowance(
            AllowanceStatus.MONTH_OVERSPENT,
            daily_quota=0,
            available=0,
            overspent=daily_today - left,  # 截至今天的累计超支，包含今天的支出
        )
    days_left = monthrange(today.year, today.month)[1] - today.day + 1
    quota = left // days_left
    remaining = quota - daily_today
    if remaining < 0:
        return DailyAllowance(AllowanceStatus.TODAY_OVERSPENT, quota, 0, -remaining)
    return DailyAllowance(AllowanceStatus.NORMAL, quota, remaining, 0)


def parse_month(text: str) -> str:
    cleaned = text.strip()
    if _MONTH.fullmatch(cleaned) is None:
        raise ValidationError("月份不正确，请使用 2026-01 这样的格式")
    return cleaned


class BudgetService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._budgets = BudgetRepository(conn)
        self._categories = CategoryRepository(conn)
        self._transactions = TransactionRepository(conn)

    def get_budget(self, month: str) -> Budget | None:
        return self._budgets.get(parse_month(month))

    def set_budget(self, month: str, total: str, fixed_reserve: str) -> Budget:
        budget = Budget(
            parse_month(month),
            parse_amount(total),
            parse_amount(fixed_reserve, allow_zero=True),
        )
        if budget.fixed_reserve > budget.total:
            raise ValidationError("固定支出预留不能超过月总预算")
        with transaction(self._conn):
            self._budgets.save(budget)
        return budget

    def category_budgets(self, month: str) -> dict[int, int]:
        return self._budgets.category_budgets(parse_month(month))

    def set_category_budget(self, month: str, category_id: int, amount: str) -> None:
        month, minor = parse_month(month), parse_amount(amount)
        with transaction(self._conn):
            category = self._categories.get(category_id)
            if category is None or category.kind is not Kind.EXPENSE:
                raise ValidationError("请选择有效的支出分类")
            if self._budgets.get(month) is None:
                raise ValidationError("请先设置当月总预算")
            self._budgets.save_category_budget(month, category_id, minor)

    def remove_category_budget(self, month: str, category_id: int) -> None:
        with transaction(self._conn):
            self._budgets.delete_category_budget(parse_month(month), category_id)

    def daily_allowance(self, today: date | None = None) -> DailyAllowance:
        """today 默认取电脑本地日期；传入参数仅用于测试。"""
        today = today or date.today()
        budget = self._budgets.get(f"{today:%Y-%m}")
        if budget is None:
            return DailyAllowance(AllowanceStatus.NO_BUDGET)
        first = today.replace(day=1)
        last = today.replace(day=monthrange(today.year, today.month)[1])

        def spent(start: date, end: date, *, fixed: bool) -> int:
            return self._transactions.sum_expenses(
                start.isoformat(), end.isoformat(), fixed=fixed
            )

        return calculate_allowance(
            budget,
            fixed_actual=spent(first, last, fixed=True),
            # 今天是 1 日时区间为空，合计自然为 0
            daily_before_today=spent(first, today - timedelta(days=1), fixed=False),
            daily_today=spent(today, today, fixed=False),
            today=today,
        )
