from decimal import Decimal

import pytest

from app.models import Currency, ValidationError


def test_add_and_delete(ledger, entry):
    saved = ledger.add_transaction(entry(amount="12,50", note="  午饭  "))
    assert saved.data.amount_minor == saved.data.amount_pln == 1250
    assert saved.data.note == "午饭"
    assert ledger.list_transactions("2026-04-01", "2026-04-30") == [saved]
    ledger.delete_transaction(saved.id)
    assert ledger.list_transactions("2026-04-01", "2026-04-30") == []


def test_ten_dimes_make_one(ledger, entry):
    """验收标准 2：10 笔 0.10 PLN 合计 1.00。"""
    for _ in range(10):
        ledger.add_transaction(entry(amount="0.10"))
    rows = ledger.list_transactions("2026-04-01", "2026-04-30")
    assert sum(row.data.amount_pln for row in rows) == 100


def test_rate_change_does_not_touch_history(ledger, entry):
    """验收标准 3。"""
    ledger.set_rate("1.90")
    old = ledger.add_transaction(entry(amount="100", currency="CNY"))
    assert (old.data.amount_pln, old.data.rate) == (5263, Decimal("1.90"))

    ledger.set_rate("2.00")
    assert ledger.get_transaction(old.id) == old
    assert (
        ledger.add_transaction(entry(amount="100", currency="CNY")).data.amount_pln
        == 5000
    )


def test_edit_keeps_original_rate(ledger, entry):
    ledger.set_rate("1.90")
    old = ledger.add_transaction(entry(amount="100", currency="CNY"))
    ledger.set_rate("2.00")
    edited = ledger.update_transaction(
        old.id, entry(amount="200", currency="CNY", note="改")
    )
    assert (edited.data.amount_pln, edited.data.rate) == (10526, Decimal("1.90"))
    assert edited.created_at == old.created_at


def test_pln_entry_without_rate(ledger, entry):
    saved = ledger.add_transaction(entry())
    assert saved.data.rate is None
    ledger.set_rate("2")
    assert ledger.update_transaction(saved.id, entry(note="改")).data.rate is None
    switched = ledger.update_transaction(saved.id, entry(currency="CNY"))
    assert (switched.data.currency, switched.data.amount_pln) == (Currency.CNY, 625)


def test_cny_needs_rate(ledger, entry):
    with pytest.raises(ValidationError, match="请先设置汇率"):
        ledger.add_transaction(entry(currency="CNY"))


@pytest.mark.parametrize("text", ["", "0", "-1"])
def test_invalid_rate_is_not_saved(ledger, text):
    ledger.set_rate("1.90")
    with pytest.raises(ValidationError):
        ledger.set_rate(text)
    assert ledger.current_rate() == Decimal("1.90")


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ({"amount": ""}, "请输入金额"),
        ({"amount": "-1"}, "负数"),
        ({"amount": "0"}, "大于 0"),
        ({"occurred_on": ""}, "请选择日期"),
        ({"occurred_on": "2026-02-29"}, "日期不正确"),
        ({"occurred_on": "20260410"}, "日期不正确"),
        ({"occurred_on": "2026-W15-5"}, "日期不正确"),
        ({"occurred_on": "10.04.2026"}, "日期不正确"),
        ({"kind": "transfer"}, "收入或支出"),
        ({"kind": "income"}, "不符"),
        ({"currency": "EUR"}, "币种"),
        ({"category_id": 999}, "有效的分类"),
    ],
)
def test_invalid_input_never_reaches_database(ledger, conn, entry, bad, message):
    """验收标准 6：新增和修改都要拦住，并给出中文提示。"""
    saved = ledger.add_transaction(entry())
    with pytest.raises(ValidationError, match=message):
        ledger.add_transaction(entry(**bad))
    with pytest.raises(ValidationError, match=message):
        ledger.update_transaction(saved.id, entry(**bad))
    assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 1
    assert ledger.get_transaction(saved.id) == saved


def test_leap_day_is_accepted(ledger, entry):
    assert (
        ledger.add_transaction(entry(occurred_on="2028-02-29")).data.occurred_on
        == "2028-02-29"
    )


def test_missing_transaction(ledger, entry):
    with pytest.raises(ValidationError, match="不存在"):
        ledger.update_transaction(1, entry())
    with pytest.raises(ValidationError, match="不存在"):
        ledger.delete_transaction(1)


def test_sql_in_note_is_plain_text(ledger, entry):
    note = "'); DROP TABLE transactions; --"
    assert ledger.add_transaction(entry(note=note)).data.note == note
    assert len(ledger.list_transactions("2026-04-01", "2026-04-30")) == 1


def test_used_category_can_only_be_disabled(ledger, entry, category_id):
    food = category_id("餐饮")
    saved = ledger.add_transaction(entry())
    with pytest.raises(ValidationError, match="只能停用"):
        ledger.delete_category(food)

    ledger.set_category_disabled(food, True)
    assert food not in [c.id for c in ledger.list_categories()]
    with pytest.raises(ValidationError, match="已停用"):
        ledger.add_transaction(entry())
    # 旧账目仍可修改，不必被迫换分类
    assert ledger.update_transaction(saved.id, entry(amount="1")).data.amount_pln == 100

    ledger.set_category_disabled(food, False)
    ledger.add_transaction(entry())


def test_unused_category_can_be_deleted(ledger):
    added = ledger.add_category(" 宠物 ", "expense")
    assert added.name == "宠物"
    with pytest.raises(ValidationError, match="已存在"):
        ledger.add_category("宠物", "expense")
    ledger.delete_category(added.id)
    assert added not in ledger.list_categories(include_disabled=True)


def test_invalid_categories(ledger):
    with pytest.raises(ValidationError, match="分类名称"):
        ledger.add_category("  ", "expense")
    with pytest.raises(ValidationError, match="固定支出"):
        ledger.add_category("奖金", "income", is_fixed=True)
