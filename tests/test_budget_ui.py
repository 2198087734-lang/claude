"""阶段 3：首页、预算页及其服务层。日期固定，使用内存数据库和虚构数据。"""

import random
from calendar import monthrange
from datetime import date, timedelta
from decimal import ROUND_FLOOR, Decimal

import pytest
from PySide6.QtCore import Qt

from app.models import TransactionFilter
from app.services import budget as budget_service
from app.ui import main_window as main_window_module
from app.ui.budget_page import CategoryBudgetDialog, shift_month
from app.ui.main_window import MainWindow
from app.ui.transaction_dialog import TransactionDialog


@pytest.fixture
def set_today(monkeypatch):
    """让程序认为今天是指定日期。"""

    def change(*day):
        class FixedDate(date):
            @classmethod
            def today(cls):
                return date(*day)

        for module in (budget_service, main_window_module):
            monkeypatch.setattr(module, "date", FixedDate)
        monkeypatch.setattr("app.ui.budget_page.date", FixedDate)

    change(2026, 4, 11)
    return change


@pytest.fixture
def window(qtbot, conn, set_today):
    created = MainWindow(conn)
    qtbot.addWidget(created)
    created.show()
    return created


@pytest.fixture
def home(window):
    return window.dashboard


@pytest.fixture
def page(window):
    window.open_page(window.budget)
    return window.budget


@pytest.fixture
def required_case(ledger, budgets, entry):
    """第 6 节必过用例：预算 3000，预留 1500，到 10 日支出 600，11 日支出 30。"""
    budgets.set_budget("2026-04", "3000", "1500")
    ledger.add_transaction(entry("餐饮", amount="400", occurred_on="2026-04-01"))
    ledger.add_transaction(entry("交通", amount="200", occurred_on="2026-04-10"))
    ledger.add_transaction(entry("餐饮", amount="30", occurred_on="2026-04-11"))


def month_values(home):
    return {name: label.text() for name, label in home.month_values.items()}


def row_of(page, name):
    return next(
        r for r in range(page.table.rowCount()) if page.table.item(r, 0).text() == name
    )


def row_texts(page, name):
    row = row_of(page, name)
    return [page.table.item(row, c).text() for c in range(5)]


def set_category_budget(page, monkeypatch, name, amount):
    """选中分类，在弹窗中填写金额并保存；返回弹窗里的错误提示。"""
    errors = []

    def fake_exec(dialog):
        dialog.amount.setText(amount)
        dialog.save_button.click()
        errors.append(dialog.error.text())

    monkeypatch.setattr(CategoryBudgetDialog, "exec", fake_exec)
    page.table.selectRow(row_of(page, name))
    page.edit_button.click()
    return errors[0]


# ---- 服务层 ----


def test_dashboard_matches_independent_calculation(ledger, budgets, entry):
    """用另一套算法（逐笔累加 + Decimal）核对首页全部数字。"""
    rng = random.Random(20260411)
    ledger.set_rate("1.90")
    fixed_names, daily_names = ("房租", "水电网费"), ("餐饮", "交通", "学习")
    names = {c.id: c.name for c in ledger.list_categories()}
    for month in range(1, 13):
        total, reserve = rng.randrange(1000, 4000), rng.randrange(0, 1000)
        budgets.set_budget(f"2028-{month:02d}", str(total), str(reserve))
        last = monthrange(2028, month)[1]
        for _ in range(25):
            name = rng.choice((*fixed_names, *daily_names, "工资"))
            ledger.add_transaction(
                entry(
                    name,
                    kind="income" if name == "工资" else "expense",
                    amount=f"{rng.randrange(1, 25000) / 100:.2f}",
                    currency=rng.choice(("PLN", "CNY")),
                    occurred_on=f"2028-{month:02d}-{rng.randint(1, last):02d}",
                )
            )
        for day in (1, rng.randint(2, last - 1), last):
            today = date(2028, month, day)
            rows = [
                (r.data.occurred_on, names[r.data.category_id], r.data.amount_pln)
                for r in ledger.search(TransactionFilter()).transactions
                if r.data.occurred_on.startswith(f"2028-{month:02d}")
            ]

            def pln(rows, wanted, keep=lambda _: True):
                return (
                    Decimal(sum(a for d, n, a in rows if n in wanted and keep(d))) / 100
                )

            now = today.isoformat()
            fixed = pln(rows, fixed_names)
            before = pln(rows, daily_names, lambda d, now=now: d < now)
            spent = pln(rows, daily_names, lambda d, now=now: d == now)
            pool = Decimal(total) - max(Decimal(reserve), fixed)
            quota = ((pool - before) / (last - day + 1)).quantize(
                Decimal("0.01"), ROUND_FLOOR
            )
            state = budgets.dashboard(today)
            assert Decimal(state.overview.income) / 100 == pln(rows, ("工资",))
            assert Decimal(state.overview.fixed_spent) / 100 == fixed
            assert Decimal(state.overview.daily_pool) / 100 == pool
            assert Decimal(state.daily_before_today) / 100 == before
            assert Decimal(state.daily_today) / 100 == spent
            assert Decimal(state.allowance.daily_quota) / 100 == max(quota, 0)
            expected = max(quota - spent, 0) if pool >= before else 0
            assert Decimal(state.allowance.available) / 100 == expected
            assert (
                state.daily_before_today + state.daily_today + state.daily_after_today
                == state.overview.daily_spent
            )


def test_overview_equals_list_totals(ledger, budgets, entry, required_case):
    """验收标准 5：同一时间段内首页概况与账目列表合计一致。"""
    ledger.add_transaction(entry("工资", kind="income", amount="100"))
    ledger.add_transaction(entry("房租", amount="1500", occurred_on="2026-04-30"))
    ledger.add_transaction(entry(amount="7", occurred_on="2026-03-31"))
    ledger.add_transaction(entry(amount="7", occurred_on="2026-05-01"))
    view = ledger.search(TransactionFilter("2026-04-01", "2026-04-30"))
    overview = budgets.month_overview("2026-04")
    assert (overview.income, overview.expense) == (view.income_pln, view.expense_pln)
    assert sum(u.spent for u in overview.categories) == view.expense_pln == 213000


@pytest.mark.parametrize(
    ("month", "step", "expected"),
    [
        ("2026-12", 1, "2027-01"),
        ("2026-01", -1, "2025-12"),
        ("2028-02", 1, "2028-03"),
        ("2026-03", -1, "2026-02"),
    ],
)
def test_shift_month(month, step, expected):
    assert shift_month(month, step) == expected


# ---- 首页 ----


def test_home_is_first_page(window, home):
    assert window.pages.currentWidget() is home


def test_home_without_budget(window, home):
    """未设置预算：提示去设置，不显示 0。"""
    assert "尚未设置本月预算" in home.message.text() and home.message.isVisible()
    assert not home.available.isVisible() and not home.quota.isVisible()
    assert month_values(home)["月总预算"] == "未设置"
    window.budget.show_month("2025-01")
    home.budget_button.click()
    assert window.pages.currentWidget() is window.budget
    assert window.budget.month == "2026-04"


def test_home_required_case(home, required_case):
    home.refresh()
    assert home.available.text() == "15.00 PLN"
    assert home.quota.text() == "今日额度 45.00 PLN　今日日常支出 30.00 PLN"
    assert "1500.00 PLN − 截至昨日的日常支出 600.00 PLN" in home.formula.text()
    assert "剩余 20 天" in home.formula.text()
    assert not home.message.isVisible() and not home.budget_button.isVisible()
    assert month_values(home) == {
        "月总预算": "3000.00 PLN",
        "收入合计": "0.00 PLN",
        "支出合计": "630.00 PLN",
        "固定支出": "0.00 PLN",
        "日常支出": "630.00 PLN",
        "日常预算剩余": "870.00 PLN",
    }


def test_home_income_does_not_raise_quota(home, ledger, entry, required_case):
    ledger.add_transaction(entry("工资", kind="income", amount="5000"))
    home.refresh()
    assert home.available.text() == "15.00 PLN"
    assert month_values(home)["收入合计"] == "5000.00 PLN"


def test_home_today_overspent(home, ledger, entry, required_case):
    ledger.add_transaction(entry(amount="20", occurred_on="2026-04-11"))
    home.refresh()
    assert home.available.text() == "0.00 PLN"
    assert home.message.text() == "今日超支 5.00 PLN" and home.message.isVisible()
    assert home.available.property("tone") == "bad"


def test_home_month_overspent(home, ledger, entry, required_case):
    ledger.add_transaction(entry(amount="1000", occurred_on="2026-04-05"))
    home.refresh()
    assert home.available.text() == "0.00 PLN"
    assert home.message.text() == "本月日常预算已超支 130.00 PLN"
    assert "今日额度为 0" in home.formula.text()
    assert month_values(home)["日常预算剩余"] == "-130.00 PLN"


def test_home_fixed_over_reserve(home, ledger, entry, required_case):
    """固定支出 1700 超过预留 1500：预算池 1300，额度 35.00，剩余 5.00。"""
    ledger.add_transaction(entry("房租", amount="1700", occurred_on="2026-04-02"))
    home.refresh()
    assert home.available.text() == "5.00 PLN"
    assert "200.00 PLN 从日常预算中扣除" in home.month_notes["固定支出"].text()


def test_home_future_spending_is_explained(home, ledger, entry, required_case):
    assert not home.future.isVisible()
    ledger.add_transaction(entry(amount="50", occurred_on="2026-04-20"))
    home.refresh()
    assert home.available.text() == "15.00 PLN"
    assert "50.00 PLN" in home.future.text() and home.future.isVisible()
    assert "含今天之后的 50.00 PLN" in home.month_notes["日常支出"].text()


def test_home_category_alert(home, budgets, category_id, required_case):
    budgets.set_category_budget("2026-04", category_id("餐饮"), "430")
    home.refresh()
    assert not home.category_alert.isVisible()  # 刚好用完不算超支
    budgets.set_category_budget("2026-04", category_id("餐饮"), "400")
    home.refresh()
    assert "餐饮 超支 30.00 PLN" in home.category_alert.text()
    assert home.category_alert.isVisible()


def test_home_adds_entry(home, ledger, category_id, required_case, monkeypatch):
    def fake_exec(dialog):
        dialog.date.setDate(dialog.date.date().fromString("2026-04-11", "yyyy-MM-dd"))
        dialog.amount.setText("10")
        dialog.category.setCurrentIndex(dialog.category.findData(category_id("交通")))
        dialog.save_button.click()

    monkeypatch.setattr(TransactionDialog, "exec", fake_exec)
    home.add_button.click()
    assert home.available.text() == "5.00 PLN"


def test_new_entry_shortcut_on_both_pages(qtbot, window, monkeypatch):
    """首页和账目页都用 ⌘N；两个按钮不能互相冲突或打开两次。"""
    parents = []
    monkeypatch.setattr(TransactionDialog, "exec", lambda d: parents.append(d.parent()))
    for current in (window.dashboard, window.transactions):
        window.open_page(current)
        window.activateWindow()
        qtbot.keyClick(window, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
        # Qt 会先显示约 0.1 秒的按下效果再触发，必须等它完成
        qtbot.waitUntil(lambda page=current: page in parents, timeout=2000)
    qtbot.wait(200)
    assert parents == [window.dashboard, window.transactions]


def test_home_rolls_over_at_midnight(window, home, required_case, set_today):
    home.refresh()
    set_today(2026, 4, 12)
    window.check_date()
    # (1500 − 630) ÷ 19 = 45.789…，向下取整
    assert home.available.text() == "45.78 PLN"
    set_today(2026, 5, 1)
    window.check_date()
    assert "尚未设置本月预算" in home.message.text()


# ---- 预算页 ----


def test_page_saves_budget(window, page, budgets):
    assert "尚未设置" in page.status.text()
    page.total.setText("3 000,00")
    page.reserve.setText("1500")
    page.save_button.click()
    saved = budgets.get_budget("2026-04")
    assert (saved.total, saved.fixed_reserve) == (300000, 150000)
    assert page.status.text().startswith("已保存。日常预算池 1500.00 PLN")
    assert page.total.text() == "3000.00"
    window.open_page(window.dashboard)
    assert window.dashboard.available.text() == "75.00 PLN"  # 1500 ÷ 20


@pytest.mark.parametrize(
    ("total", "reserve", "message"),
    [
        ("", "0", "请输入金额"),
        ("0", "0", "大于 0"),
        ("-1", "0", "负数"),
        ("100", "abc", "格式不正确"),
        ("100", "100.01", "不能超过"),
    ],
)
def test_page_rejects_bad_budget(page, budgets, total, reserve, message):
    page.total.setText(total)
    page.reserve.setText(reserve)
    page.save_button.click()
    assert message in page.error.text() and page.error.isVisible()
    assert page.total.text() == total  # 保留输入，方便修改
    assert budgets.get_budget("2026-04") is None


def test_page_months_are_independent(page, budgets, required_case):
    page.refresh()
    assert not page.current_button.isEnabled()
    page.next_button.click()
    assert (page.month_label.text(), page.total.text()) == ("2026-05", "")
    page.total.setText("2000")
    page.reserve.setText("0")
    page.save_button.click()
    page.current_button.click()
    assert (page.month_label.text(), page.total.text()) == ("2026-04", "3000.00")
    page.previous_button.click()
    assert page.month_label.text() == "2026-03"
    assert budgets.get_budget("2026-05").total == 200000


def test_page_category_budgets(page, budgets, category_id, required_case, monkeypatch):
    page.refresh()
    assert row_texts(page, "餐饮") == ["餐饮", "日常", "未设置", "430.00 PLN", ""]
    assert row_texts(page, "房租")[1] == "固定"
    page.total.setText("3100")  # 尚未保存的输入不应被分类操作清掉
    assert set_category_budget(page, monkeypatch, "餐饮", "500,5") == ""
    assert row_texts(page, "餐饮")[2:] == ["500.50 PLN", "430.00 PLN", "70.50 PLN"]
    assert set_category_budget(page, monkeypatch, "餐饮", "400") == ""
    assert row_texts(page, "餐饮")[4] == "超支 30.00 PLN"
    assert "负数" in set_category_budget(page, monkeypatch, "餐饮", "-1")
    assert budgets.category_budgets("2026-04") == {category_id("餐饮"): 40000}
    set_category_budget(page, monkeypatch, "交通", "2700")
    assert "3100.00 PLN，已超过月总预算" in page.category_note.text()
    assert set_category_budget(page, monkeypatch, "餐饮", " ") == ""
    assert row_texts(page, "餐饮")[2] == "未设置"
    assert page.total.text() == "3100"


def test_page_category_needs_month_budget(page):
    page.table.selectRow(0)
    assert not page.edit_button.isEnabled()
    assert "请先保存月预算" in page.category_note.text()


def test_page_shows_used_disabled_category(page, ledger, category_id, required_case):
    for name in ("餐饮", "娱乐"):
        ledger.set_category_disabled(category_id(name), True)
    page.refresh()
    names = [page.table.item(r, 0).text() for r in range(page.table.rowCount())]
    assert "餐饮（已停用）" in names  # 当月有账目，合计才对得上
    assert not any("娱乐" in name for name in names)


def test_page_overspent_status(page, ledger, entry, required_case):
    ledger.add_transaction(entry("房租", amount="2500", occurred_on="2026-04-02"))
    page.refresh()
    assert "日常预算已超支 130.00 PLN" in page.status.text()
    assert "固定支出比预留多 1000.00 PLN" in page.status.text()
    assert page.status.property("tone") == "bad"


def test_days_add_up_when_spending_exact_quota(ledger, budgets, entry, category_id):
    """每天按首页显示的可用金额花完，月底不会超支。"""
    budgets.set_budget("2028-02", "1000", "0")
    day = date(2028, 2, 1)
    while day.month == 2:
        available = budgets.dashboard(day).allowance.available
        ledger.add_transaction(
            entry(amount=f"{Decimal(available) / 100}", occurred_on=day.isoformat())
        )
        day += timedelta(days=1)
    assert budgets.month_overview("2028-02").daily_left == 0
