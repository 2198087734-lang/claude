"""界面测试：在不显示窗口的模式下操作真实控件，使用内存数据库。"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtWidgets import QApplication

import main as program
from app.db.connection import connect
from app.db.schema import initialize
from app.models import TransactionFilter
from app.ui import settings_page, transactions
from app.ui.common import confirm
from app.ui.main_window import MainWindow
from app.ui.settings_page import CategoryDialog
from app.ui.transaction_dialog import TransactionDialog
from app.ui.transactions import preset_range

TODAY = date.today().isoformat()


@pytest.fixture
def window(qtbot, conn):
    main_window = MainWindow(conn)
    qtbot.addWidget(main_window)
    main_window.show()
    return main_window


@pytest.fixture
def page(window):
    window.open_page(window.transactions)
    return window.transactions


@pytest.fixture
def settings(window):
    window.open_page(window.settings)
    return window.settings


@pytest.fixture
def dialog(qtbot, ledger):
    def make(existing=None):
        created = TransactionDialog(ledger, existing)
        qtbot.addWidget(created)
        created.show()
        return created

    return make


@pytest.fixture
def fill_dialog(monkeypatch):
    """弹窗打开后自动填写并点保存，代替人工操作。"""

    def install(dialog_class, fill):
        def fake_exec(self):
            fill(self)
            self.save_button.click()
            return self.result()

        monkeypatch.setattr(dialog_class, "exec", fake_exec)

    return install


def choose(combo, text):
    index = combo.findText(text)
    assert index >= 0, f"下拉框里没有 {text}"
    combo.setCurrentIndex(index)


def options(combo):
    return [combo.itemText(i) for i in range(combo.count())]


def cells(page, column):
    model = page.model
    return [model.index(r, column).data() for r in range(model.rowCount())]


def all_rows(ledger):
    return ledger.search(TransactionFilter()).transactions


# ---- 账目弹窗 ----


def test_dialog_adds_by_keyboard(qtbot, dialog, ledger):
    box = dialog()
    qtbot.keyClicks(box.amount, "12,50")
    choose(box.category, "餐饮")
    box.note.insert("obiad 午饭")  # keyClicks 只支持英文按键
    qtbot.keyClick(box.note, Qt.Key.Key_Return)
    assert not box.isVisible()
    [saved] = all_rows(ledger)
    assert saved == box.saved
    assert (saved.data.amount_minor, saved.data.occurred_on) == (1250, TODAY)
    assert saved.data.note == "obiad 午饭"


@pytest.mark.parametrize(
    ("amount", "category", "message"),
    [
        ("", "餐饮", "请输入金额"),
        ("-5", "餐饮", "负数"),
        ("0", "餐饮", "大于 0"),
        ("abc", "餐饮", "格式不正确"),
        ("12.50", None, "有效的分类"),
    ],
)
def test_dialog_shows_error_and_stays_open(dialog, ledger, amount, category, message):
    """验收标准 6：不入库，并有中文提示。"""
    box = dialog()
    box.amount.setText(amount)
    if category:
        choose(box.category, category)
    box.save_button.click()
    assert box.isVisible() and box.error.isVisible()
    assert message in box.error.text()
    assert all_rows(ledger) == []


def test_dialog_cancel_saves_nothing(dialog, ledger):
    box = dialog()
    box.amount.setText("5")
    choose(box.category, "餐饮")
    box.cancel_button.click()
    assert box.saved is None and all_rows(ledger) == []


def test_dialog_categories_follow_kind(dialog, ledger, category_id):
    ledger.set_category_disabled(category_id("娱乐"), True)
    box = dialog()
    assert box.category.currentIndex() == -1  # 不预选，避免记错
    assert "餐饮" in options(box.category)
    assert not any("娱乐" in name for name in options(box.category))
    choose(box.category, "餐饮")
    choose(box.kind, "收入")
    assert options(box.category) == ["生活费", "奖学金", "工资", "其他收入"]
    assert box.category.currentIndex() == -1


def test_dialog_conversion_hint(dialog, ledger):
    box = dialog()
    assert not box.hint.isVisible()
    choose(box.currency, "CNY")
    assert "尚未设置汇率" in box.hint.text()

    ledger.set_rate("1.90")
    box = dialog()
    choose(box.currency, "CNY")
    assert "1 PLN = 1.90 CNY" in box.hint.text() and "折合" not in box.hint.text()
    box.amount.setText("100")
    choose(box.category, "餐饮")
    assert "折合 52.63 PLN" in box.hint.text()


def test_dialog_edit_prefills_and_keeps_rate(dialog, ledger, entry):
    ledger.set_rate("1.90")
    saved = ledger.add_transaction(entry(amount="100", currency="CNY", note="旧"))
    ledger.set_rate("2.00")
    box = dialog(saved)
    assert box.date.date().toString("yyyy-MM-dd") == "2026-04-10"
    assert box.amount.text() == "100.00"
    assert box.category.currentText() == "餐饮"
    assert box.note.text() == "旧"
    assert "记账时汇率 1 PLN = 1.90 CNY" in box.hint.text()
    box.amount.setText("200")
    assert "折合 105.26 PLN" in box.hint.text()
    box.save_button.click()
    assert ledger.get_transaction(saved.id).data.amount_pln == 10526


def test_dialog_edit_keeps_disabled_category(dialog, ledger, entry, category_id):
    saved = ledger.add_transaction(entry())
    ledger.set_category_disabled(category_id("餐饮"), True)
    box = dialog(saved)
    assert box.category.currentText() == "餐饮（已停用）"
    box.save_button.click()
    assert box.saved.data == saved.data


def test_dialog_future_date_hint(dialog, ledger):
    box = dialog()
    box.date.setDate(QDate.currentDate().addDays(1))
    assert "今天之后" in box.hint.text() and "每日额度" in box.hint.text()
    choose(box.kind, "收入")
    assert "每日额度" not in box.hint.text()
    choose(box.category, "工资")
    box.amount.setText("1")
    box.save_button.click()
    assert box.saved is not None  # 只提示，不阻止
    box = dialog()
    assert not box.hint.isVisible()


# ---- 账目页 ----


@pytest.mark.parametrize(
    ("preset", "today", "expected"),
    [
        ("本月", (2028, 2, 29), ((2028, 2, 1), (2028, 2, 29))),
        ("本月", (2026, 12, 31), ((2026, 12, 1), (2026, 12, 31))),
        ("上月", (2026, 1, 31), ((2025, 12, 1), (2025, 12, 31))),
        ("上月", (2026, 3, 31), ((2026, 2, 1), (2026, 2, 28))),
        ("今年", (2028, 2, 29), ((2028, 1, 1), (2028, 12, 31))),
    ],
)
def test_preset_range(preset, today, expected):
    assert preset_range(preset, date(*today)) == tuple(date(*d) for d in expected)


def test_page_add_edit_delete(page, ledger, fill_dialog, monkeypatch):
    def add(box):
        box.amount.setText("30")
        choose(box.category, "交通")

    fill_dialog(TransactionDialog, add)
    page.add_button.click()
    assert cells(page, 3) == ["30.00 PLN"]
    assert page.selected() is not None and page.notice.text() == "已保存"

    fill_dialog(TransactionDialog, lambda box: box.amount.setText("31"))
    page.edit_button.click()
    assert cells(page, 3) == ["31.00 PLN"]
    assert "支出合计 31.00 PLN" in page.summary.text()

    details = []
    monkeypatch.setattr(
        transactions, "confirm", lambda _p, _t, detail, _a: details.append(detail)
    )
    page.delete_button.click()  # 用户选择“取消”
    assert "交通" in details[0] and "31.00 PLN" in details[0]
    assert len(all_rows(ledger)) == 1

    monkeypatch.setattr(transactions, "confirm", lambda *_: True)
    page.delete_button.click()
    assert all_rows(ledger) == [] and page.model.rowCount() == 0
    assert not page.edit_button.isEnabled() and not page.delete_button.isEnabled()


def test_page_says_when_saved_entry_is_filtered_out(page, fill_dialog):
    def add(box):
        box.amount.setText("1")
        choose(box.category, "交通")
        box.date.setDate(QDate(2020, 1, 1))

    fill_dialog(TransactionDialog, add)
    page.add_button.click()
    assert page.model.rowCount() == 0
    assert "不在当前筛选范围" in page.notice.text()


def test_page_filters(qtbot, page, ledger, entry):
    ledger.set_rate("1.90")
    last_month = date.today().replace(day=1) - timedelta(days=1)
    for category, values in (
        ("餐饮", {"note": "Żabka"}),
        ("学习", {"note": "书", "currency": "CNY", "amount": "100"}),
        ("工资", {"note": "兼职", "kind": "income", "amount": "500"}),
        ("餐饮", {"note": "上月", "occurred_on": last_month.isoformat()}),
    ):
        ledger.add_transaction(entry(category, **({"occurred_on": TODAY} | values)))
    page.refresh()
    assert cells(page, 6) == ["兼职", "书", "Żabka"]
    assert page.summary.text().split("　") == [
        "共 3 笔",
        "收入合计 500.00 PLN",
        "支出合计 65.13 PLN",
    ]
    assert cells(page, 5) == ["", "1 PLN = 1.90 CNY", ""]

    choose(page.preset, "上月")
    assert cells(page, 6) == ["上月"]
    choose(page.preset, "全部日期")
    assert page.model.rowCount() == 4
    choose(page.currency, "CNY")
    assert cells(page, 6) == ["书"]
    choose(page.currency, "全部币种")
    choose(page.category, "支出 · 餐饮")
    assert cells(page, 6) == ["Żabka", "上月"]
    choose(page.kind, "收入")  # 与已选的支出分类冲突，分类回到“全部”
    assert cells(page, 6) == ["兼职"]

    page.reset_button.click()
    assert page.model.rowCount() == 3
    page.keyword.insert("żab")
    qtbot.waitUntil(lambda: cells(page, 6) == ["Żabka"], timeout=2000)


def test_page_custom_dates(page, ledger, entry):
    ledger.add_transaction(entry())
    assert not page.start.isEnabled()
    choose(page.preset, "自定义")
    assert page.start.isEnabled()
    page.start.setDate(QDate(2026, 4, 10))
    page.end.setDate(QDate(2026, 4, 10))
    assert cells(page, 0) == ["2026-04-10"]
    page.end.setDate(QDate(2026, 4, 9))
    assert page.error.isVisible() and "不能晚于" in page.error.text()
    assert page.model.rowCount() == 0
    page.reset_button.click()
    assert not page.error.isVisible()


def test_ten_thousand_rows(page, conn, category_id):
    """验收标准 7 的宽松回归线；实测耗时见 tests/demo_window.py --check。"""
    from time import perf_counter

    add_many(conn, category_id("餐饮"), 10_000)
    choose(page.preset, "全部日期")
    started = perf_counter()
    page.keyword.setText("999")
    page.refresh()
    assert perf_counter() - started < 0.5
    assert page.model.rowCount() == 19  # 999、1999…9999 与 9990…9998


def add_many(conn, category, count):
    conn.executemany(
        """
        INSERT INTO transactions (occurred_on, kind, amount_minor, currency,
            amount_pln, category_id, note, created_at, updated_at)
        VALUES (?, 'expense', 100, 'PLN', 100, ?, ?, '', '')
        """,
        [(TODAY, category, f"虚构 {i}") for i in range(count)],
    )


# ---- 设置页 ----


def test_rate_settings(settings, ledger):
    assert "尚未设置" in settings.rate_status.text()
    settings.rate.setText("1,90")
    settings.rate_button.click()
    assert ledger.current_rate() == Decimal("1.90")
    assert "1 PLN = 1.90 CNY" in settings.rate_status.text()
    for bad, message in (("0", "大于 0"), ("", "请输入汇率"), ("-1", "负数")):
        settings.rate.setText(bad)
        settings.rate_button.click()
        assert message in settings.rate_error.text()
        assert ledger.current_rate() == Decimal("1.90")


def select_category(settings, name):
    [item] = settings.table.findItems(name, Qt.MatchFlag.MatchExactly)
    settings.table.selectRow(item.row())


def test_category_add_rename_delete(settings, ledger, fill_dialog, monkeypatch):
    settings.rate.setText("1.8")  # 尚未保存的输入不应被分类操作清掉

    fill_dialog(CategoryDialog, lambda box: box.name.setText("宠物"))
    settings.add_button.click()
    assert settings.selected().name == "宠物"
    fill_dialog(CategoryDialog, lambda box: box.name.setText("猫"))
    settings.edit_button.click()
    assert settings.selected().name == "猫"
    monkeypatch.setattr(settings_page, "confirm", lambda *_: True)
    settings.delete_button.click()
    assert "猫" not in [c.name for c in ledger.list_categories(include_disabled=True)]
    assert settings.rate.text() == "1.8"


def test_used_category_disable_only(
    window, settings, ledger, entry, category_id, monkeypatch
):
    ledger.add_transaction(entry(occurred_on=TODAY))
    warnings = []
    monkeypatch.setattr(settings_page, "warn", lambda *args: warnings.append(args))
    select_category(settings, "餐饮")
    settings.delete_button.click()
    assert "不能删除" in warnings[0][1]
    settings.toggle_button.click()
    assert settings.toggle_button.text() == "重新启用"
    assert category_id("餐饮") not in [c.id for c in ledger.list_categories()]
    window.open_page(window.transactions)  # 切回账目页时显示最新的分类状态
    assert cells(window.transactions, 2) == ["餐饮（已停用）"]
    window.open_page(window.settings)
    settings.toggle_button.click()
    assert category_id("餐饮") in [c.id for c in ledger.list_categories()]


def test_fixed_change_asks_only_when_used(
    qtbot, ledger, entry, category_id, monkeypatch
):
    asked = []
    monkeypatch.setattr(settings_page, "confirm", lambda *args: asked.append(args))

    def toggle_fixed(name):
        category = next(c for c in ledger.list_categories() if c.name == name)
        box = CategoryDialog(ledger, category)
        qtbot.addWidget(box)
        assert not box.kind.isEnabled()
        box.fixed.setChecked(not category.is_fixed)
        box.save_button.click()
        return next(c for c in ledger.list_categories() if c.name == name).is_fixed

    assert toggle_fixed("交通") is True and not asked
    ledger.add_transaction(entry())
    assert toggle_fixed("餐饮") is False and len(asked) == 1  # 选择“取消”，未修改


def test_category_dialog_rules(qtbot, ledger):
    box = CategoryDialog(ledger)
    qtbot.addWidget(box)
    box.fixed.setChecked(True)
    choose(box.kind, "收入")
    assert not box.fixed.isEnabled() and not box.fixed.isChecked()
    box.name.setText("工资")
    box.save_button.click()
    assert "已存在" in box.error.text() and box.saved is None


# ---- 确认框与程序入口 ----


@pytest.mark.parametrize(("press", "expected"), [("删除", True), ("取消", False)])
def test_confirm_buttons(qtbot, page, press, expected):
    defaults = []

    def click():  # 这里不写断言：失败会让弹窗无人关闭，测试一直等待
        box = QApplication.activeModalWidget()
        defaults.append(box.defaultButton().text())
        next(b for b in box.buttons() if b.text() == press).click()

    QTimer.singleShot(50, click)
    assert confirm(page, "标题", "说明", "删除") is expected
    assert defaults == ["取消"]


def test_program_restart_keeps_data(qtbot, tmp_path, monkeypatch, entry):
    """验收标准 1：重启后数据仍在。走 main.py 的真实启动过程。"""
    path = tmp_path / "finance.db"
    seen = []

    def fake_exec():
        window = next(
            w
            for w in QApplication.topLevelWidgets()
            if isinstance(w, MainWindow) and w.isVisible()
        )
        page = window.transactions
        if not seen:
            page._ledger.add_transaction(entry(occurred_on=TODAY, note="重启"))
        page.refresh()
        seen.append(cells(page, 6))
        window.close()
        return 0

    monkeypatch.setattr(program.sys, "excepthook", program.sys.excepthook)
    monkeypatch.setattr(QApplication, "exec", staticmethod(fake_exec))
    assert program.main(path) == 0
    assert program.main(path) == 0
    assert seen == [["重启"], ["重启"]]


def test_program_refuses_bad_database(qtbot, tmp_path, monkeypatch):
    warnings = []
    monkeypatch.setattr(program, "warn", lambda *args: warnings.append(args))
    monkeypatch.setattr(program.sys, "excepthook", program.sys.excepthook)
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"not a database" * 100)
    before = broken.read_bytes()
    assert program.main(broken) == 1
    assert broken.read_bytes() == before

    newer = tmp_path / "newer.db"
    conn = connect(newer)
    initialize(conn)
    conn.execute("PRAGMA user_version = 99")
    conn.close()
    assert program.main(newer) == 1
    assert "比程序新" in warnings[1][2]
