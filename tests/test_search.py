"""账目筛选与分类修改（服务层）。"""

from datetime import date

import pytest

from app.models import TransactionFilter, ValidationError


@pytest.fixture
def notes(ledger, entry):
    """录入几笔账，返回“按条件筛选后得到的备注集合”。"""
    ledger.set_rate("1.90")
    for note, category, values in (
        ("Żabka 午饭", "餐饮", {"occurred_on": "2026-04-01"}),
        ("100% 折扣_书", "学习", {"occurred_on": "2026-04-15"}),
        ("家里", "生活费", {"kind": "income", "currency": "CNY", "amount": "100"}),
        ("四月末", "餐饮", {"occurred_on": "2026-04-30", "currency": "CNY"}),
        ("五月", "餐饮", {"occurred_on": "2026-05-01"}),
    ):
        ledger.add_transaction(entry(category, note=note, **values))

    def search(**criteria):
        view = ledger.search(TransactionFilter(**criteria))
        return {row.data.note.split()[0] for row in view.transactions}

    return search


def test_each_filter(notes, category_id):
    assert len(notes()) == 5
    assert notes(start="2026-04-01", end="2026-04-30") == {
        "Żabka",
        "100%",
        "家里",
        "四月末",
    }
    assert notes(start="2026-05-01") == {"五月"}
    assert notes(end="2026-04-01") == {"Żabka"}
    assert notes(kind="income") == {"家里"}
    assert notes(category_id=category_id("餐饮")) == {"Żabka", "四月末", "五月"}
    assert notes(currency="CNY") == {"家里", "四月末"}


def test_filters_combine(notes, category_id):
    assert notes(category_id=category_id("餐饮"), currency="CNY", end="2026-04-30") == {
        "四月末"
    }
    assert notes(kind="income", currency="PLN") == set()


@pytest.mark.parametrize(
    ("keyword", "found"),
    [
        ("żabka", {"Żabka"}),  # 波兰语字母也不区分大小写
        ("ŻABKA", {"Żabka"}),
        ("  午饭 ", {"Żabka"}),
        ("%", {"100%"}),  # 通配符按普通字符处理
        ("_", {"100%"}),
        ("' OR 1=1 --", set()),
    ],
)
def test_keyword(notes, keyword, found):
    assert notes(keyword=keyword) == found


def test_totals_match_rows(ledger, notes):
    view = ledger.search(TransactionFilter(end="2026-04-30"))
    assert view.income_pln == 5263
    assert view.expense_pln == 1250 + 1250 + 658  # 12.50 CNY ÷ 1.90 = 6.58
    assert [r.data.occurred_on for r in view.transactions] == sorted(
        (r.data.occurred_on for r in view.transactions), reverse=True
    )


@pytest.mark.parametrize(
    ("criteria", "message"),
    [
        ({"start": "2026-05-01", "end": "2026-04-01"}, "不能晚于"),
        ({"start": "2026-02-30"}, "日期不正确"),
        ({"kind": "x"}, "收入或支出"),
        ({"currency": "EUR"}, "币种"),
    ],
)
def test_invalid_filter(ledger, criteria, message):
    with pytest.raises(ValidationError, match=message):
        ledger.search(TransactionFilter(**criteria))


def test_preview_saves_nothing(ledger, entry):
    ledger.set_rate("1.90")
    cny = entry(amount="100", currency="CNY")
    assert ledger.preview_transaction(cny).amount_pln == 5263
    assert ledger.search(TransactionFilter()).transactions == []
    saved = ledger.add_transaction(cny)
    ledger.set_rate("2")
    assert ledger.preview_transaction(cny, saved.id).amount_pln == 5263
    assert ledger.preview_transaction(cny).amount_pln == 5000


def test_update_category(ledger, entry, category_id):
    food = category_id("餐饮")
    saved = ledger.add_transaction(entry())
    updated = ledger.update_category(food, " 吃饭 ", is_fixed=False)
    assert (updated.id, updated.name) == (food, "吃饭")
    assert ledger.get_transaction(saved.id) == saved
    # 名称不变、只改固定支出，不应误报重名
    assert ledger.update_category(food, "吃饭", is_fixed=True).is_fixed


def test_update_category_rejects(ledger, category_id):
    before = ledger.list_categories(include_disabled=True)
    for args, message in (
        ((category_id("餐饮"), "交通", False), "已存在"),
        ((category_id("餐饮"), " ", False), "分类名称"),
        ((category_id("工资"), "工资", True), "固定支出"),
        ((999, "新", False), "有效的分类"),
    ):
        with pytest.raises(ValidationError, match=message):
            ledger.update_category(args[0], args[1], is_fixed=args[2])
    assert ledger.list_categories(include_disabled=True) == before


def test_fixed_change_moves_history(ledger, budgets, entry, category_id):
    """界面上提示的内容：历史账目随分类一起改变归类。"""
    budgets.set_budget("2026-04", "3000", "1500")
    ledger.add_transaction(entry(amount="30"))
    assert budgets.daily_allowance(date(2026, 4, 10)).available == 7142 - 3000
    ledger.update_category(category_id("餐饮"), "餐饮", is_fixed=True)
    assert budgets.daily_allowance(date(2026, 4, 10)).available == 7142
