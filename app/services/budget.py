"""月预算与每日剩余可支配金额。"""

import re
import sqlite3
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from app.db.connection import transaction
from app.models import Budget, Category, Kind, ValidationError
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


@dataclass(frozen=True, slots=True)
class CategoryUsage:
    category: Category
    budget: int | None  # 未设置分类预算时为 None
    spent: int

    @property
    def left(self) -> int | None:
        """分类预算的剩余；负数表示超支。"""
        return None if self.budget is None else self.budget - self.spent


@dataclass(frozen=True, slots=True)
class MonthOverview:
    """整月（含日期在今天之后的账目）的收支与预算使用情况。"""

    month: str
    budget: Budget | None
    income: int
    fixed_spent: int
    daily_spent: int
    categories: list[CategoryUsage]  # 仅支出分类

    @property
    def expense(self) -> int:
        return self.fixed_spent + self.daily_spent

    @property
    def daily_pool(self) -> int | None:
        return (
            None if self.budget is None else daily_pool(self.budget, self.fixed_spent)
        )

    @property
    def daily_left(self) -> int | None:
        """日常预算池的剩余；负数表示超支。"""
        return None if self.budget is None else self.daily_pool - self.daily_spent

    @property
    def fixed_over(self) -> int:
        """固定支出超过预留的部分，会从日常预算中扣除。"""
        if self.budget is None:
            return 0
        return max(self.fixed_spent - self.budget.fixed_reserve, 0)

    @property
    def category_budget_total(self) -> int:
        return sum(usage.budget or 0 for usage in self.categories)


@dataclass(frozen=True, slots=True)
class Dashboard:
    """首页内容：今日可用金额、它的计算依据和本月概况。"""

    today: date
    allowance: DailyAllowance
    overview: MonthOverview
    daily_before_today: int
    daily_today: int
    daily_after_today: int  # 日期在今天之后的日常支出，尚未计入今日额度
    days_left: int  # 含今天


def daily_pool(budget: Budget, fixed_actual: int) -> int:
    """日常预算池 = 月总预算 − max(固定支出预留, 本月固定支出实际)"""
    return budget.total - max(budget.fixed_reserve, fixed_actual)


def month_range(month: str) -> tuple[date, date]:
    first = date.fromisoformat(f"{parse_month(month)}-01")
    return first, first.replace(day=monthrange(first.year, first.month)[1])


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
    left = daily_pool(budget, fixed_actual) - daily_before_today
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

    def month_overview(self, month: str) -> MonthOverview:
        first, last = month_range(month)
        month = f"{first:%Y-%m}"
        totals = self._transactions.totals_by_category(
            first.isoformat(), last.isoformat()
        )
        budgets = self._budgets.category_budgets(month)
        categories = self._categories.list_all(include_disabled=True)
        usages = [
            CategoryUsage(c, budgets.get(c.id), totals.get(c.id, 0))
            for c in categories
            if c.kind is Kind.EXPENSE
        ]
        return MonthOverview(
            month=month,
            budget=self._budgets.get(month),
            income=sum(
                totals.get(c.id, 0) for c in categories if c.kind is Kind.INCOME
            ),
            fixed_spent=sum(u.spent for u in usages if u.category.is_fixed),
            daily_spent=sum(u.spent for u in usages if not u.category.is_fixed),
            categories=usages,
        )

    def dashboard(self, today: date | None = None) -> Dashboard:
        """today 默认取电脑本地日期；传入参数仅用于测试。"""
        today = today or date.today()
        overview = self.month_overview(f"{today:%Y-%m}")
        first, last = month_range(overview.month)

        def daily(start: date, end: date) -> int:
            return self._transactions.sum_expenses(
                start.isoformat(), end.isoformat(), fixed=False
            )

        # 今天是 1 日时区间为空，合计自然为 0
        before = daily(first, today - timedelta(days=1))
        spent_today = daily(today, today)
        if overview.budget is None:
            allowance = DailyAllowance(AllowanceStatus.NO_BUDGET)
        else:
            allowance = calculate_allowance(
                overview.budget,
                fixed_actual=overview.fixed_spent,
                daily_before_today=before,
                daily_today=spent_today,
                today=today,
            )
        return Dashboard(
            today=today,
            allowance=allowance,
            overview=overview,
            daily_before_today=before,
            daily_today=spent_today,
            daily_after_today=overview.daily_spent - before - spent_today,
            days_left=last.day - today.day + 1,
        )

    def daily_allowance(self, today: date | None = None) -> DailyAllowance:
        return self.dashboard(today).allowance
