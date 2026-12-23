import random
from datetime import date, timedelta

import pytest

from app.models import Budget, ValidationError
from app.services.budget import AllowanceStatus, calculate_allowance


def allowance(today, *, total=300000, reserve=150000, fixed=0, before=0, spent=0):
    return calculate_allowance(
        Budget(f"{today:%Y-%m}", total, reserve),
        fixed_actual=fixed,
        daily_before_today=before,
        daily_today=spent,
        today=today,
    )


def test_required_case(ledger, budgets, entry):
    """CLAUDE.md 第 6 节必过用例，经数据库完整走一遍。"""
    budgets.set_budget("2026-04", "3000", "1500")
    ledger.add_transaction(entry("房租", occurred_on="2026-04-01", amount="1400"))
    ledger.add_transaction(entry(occurred_on="2026-04-03", amount="250"))
    ledger.add_transaction(entry(occurred_on="2026-04-10", amount="350"))
    ledger.add_transaction(entry(occurred_on="2026-04-11", amount="30"))

    result = budgets.daily_allowance(date(2026, 4, 11))
    assert result.status is AllowanceStatus.NORMAL
    assert (result.daily_quota, result.available, result.overspent) == (4500, 1500, 0)
    assert result.message == "今日剩余可用 15.00 PLN"


def test_no_budget_is_not_zero(budgets):
    result = budgets.daily_allowance(date(2026, 4, 11))
    assert result.status is AllowanceStatus.NO_BUDGET
    assert result.daily_quota is result.available is result.overspent is None
    assert "设置" in result.message


def test_only_relevant_entries_count(ledger, budgets, entry):
    """收入、上月、下月、未来日期的日常支出都不影响今日额度。"""
    budgets.set_budget("2026-04", "3000", "1500")
    today = date(2026, 4, 11)
    before = budgets.daily_allowance(today)
    ledger.add_transaction(entry("工资", kind="income", amount="5000"))
    for day in ("2026-03-31", "2026-04-12", "2026-05-01"):
        ledger.add_transaction(entry(occurred_on=day, amount="500"))
    assert budgets.daily_allowance(today) == before


def test_cny_spending_counts_in_pln(ledger, budgets, entry):
    budgets.set_budget("2026-04", "3000", "1500")
    ledger.set_rate("2")
    ledger.add_transaction(
        entry(occurred_on="2026-04-30", amount="100", currency="CNY")
    )
    assert budgets.daily_allowance(date(2026, 4, 30)).available == 150000 - 5000


def test_fixed_spending_above_reserve_reduces_pool(ledger, budgets, entry):
    budgets.set_budget("2026-04", "3000", "1500")
    # 固定支出按整月计算，月底才付的房租也计入
    ledger.add_transaction(entry("房租", occurred_on="2026-04-30", amount="1800"))
    assert budgets.daily_allowance(date(2026, 4, 1)).daily_quota == 4000


def test_today_overspent():
    result = allowance(date(2026, 4, 11), before=60000, spent=5000)
    assert result.status is AllowanceStatus.TODAY_OVERSPENT
    assert (result.daily_quota, result.available, result.overspent) == (4500, 0, 500)
    assert result.message == "今日超支 5.00 PLN"


def test_month_overspent_includes_today():
    result = allowance(date(2026, 4, 11), before=160000, spent=2000)
    assert result.status is AllowanceStatus.MONTH_OVERSPENT
    assert (result.daily_quota, result.available, result.overspent) == (0, 0, 12000)
    assert result.message == "本月日常预算已超支 120.00 PLN"


def test_one_grosz_over_is_still_over():
    result = allowance(date(2026, 4, 11), before=150001)
    assert (result.status, result.overspent) == (AllowanceStatus.MONTH_OVERSPENT, 1)


def test_exactly_used_up_is_not_overspent():
    result = allowance(date(2026, 4, 11), before=150000)
    assert (result.status, result.daily_quota, result.available) == (
        AllowanceStatus.NORMAL,
        0,
        0,
    )


@pytest.mark.parametrize(
    ("today", "quota"),
    [
        (date(2026, 4, 1), 5000),  # 30 天，月初
        (date(2026, 4, 30), 150000),  # 月末只剩今天
        (date(2026, 12, 31), 150000),  # 年末
        (date(2026, 2, 1), 5357),  # 28 天：53.571… 向下取整
        (date(2028, 2, 1), 5172),  # 闰年 29 天：51.724…
        (date(2028, 2, 28), 75000),  # 闰年 2 月 28 日还剩两天
        (date(2028, 2, 29), 150000),
    ],
)
def test_calendar_edges(today, quota):
    assert allowance(today).daily_quota == quota


def test_spending_full_quota_daily_never_exceeds_budget():
    """每天恰好花完额度：全月不超支，且月底正好用完。"""
    rng = random.Random(7)
    for _ in range(300):
        first = date(rng.randint(2024, 2032), rng.randint(1, 12), 1)
        total = rng.randint(1, 1_000_000)
        reserve = rng.randint(0, total)
        day, spent = first, 0
        while day.month == first.month:
            result = allowance(day, total=total, reserve=reserve, before=spent)
            assert result.status is AllowanceStatus.NORMAL
            spent += result.available
            day += timedelta(days=1)
        assert spent == total - reserve


def test_budget_can_be_replaced(budgets):
    budgets.set_budget("2026-04", "3000", "1500")
    saved = budgets.set_budget("2026-04", "2 500,50", "0")
    assert budgets.get_budget("2026-04") == saved == Budget("2026-04", 250050, 0)
    assert budgets.get_budget("2026-05") is None


@pytest.mark.parametrize(
    ("month", "total", "reserve", "message"),
    [
        ("2026-13", "3000", "0", "月份"),
        ("2026-4", "3000", "0", "月份"),
        ("2026-04", "", "0", "请输入金额"),
        ("2026-04", "0", "0", "大于 0"),
        ("2026-04", "3000", "-1", "负数"),
        ("2026-04", "3000", "3000.01", "不能超过"),
    ],
)
def test_invalid_budget(budgets, month, total, reserve, message):
    with pytest.raises(ValidationError, match=message):
        budgets.set_budget(month, total, reserve)
    assert budgets.get_budget("2026-04") is None


def test_category_budgets(ledger, budgets, category_id):
    food = category_id("餐饮")
    with pytest.raises(ValidationError, match="总预算"):
        budgets.set_category_budget("2026-04", food, "600")
    budgets.set_budget("2026-04", "3000", "1500")
    budgets.set_category_budget("2026-04", food, "600")
    budgets.set_category_budget("2026-04", food, "700")
    budgets.set_budget("2026-04", "3200", "1500")  # 改总预算不得清掉分类预算
    assert budgets.category_budgets("2026-04") == {food: 70000}
    with pytest.raises(ValidationError, match="支出分类"):
        budgets.set_category_budget("2026-04", category_id("工资"), "1")
    budgets.remove_category_budget("2026-04", food)
    assert budgets.category_budgets("2026-04") == {}
