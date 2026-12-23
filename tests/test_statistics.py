"""阶段 4：统计、图表与 CSV 导出。全部为虚构数据，导出文件写在临时目录。"""

import csv
import random
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QDate
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

import main as program
from app.config import CACHE_DIR
from app.models import TransactionFilter, ValidationError
from app.services import csv_export
from app.services.csv_export import CsvExportService, Separator, safe_text
from app.services.statistics import StatisticsService
from app.ui import transactions
from app.ui.charts import LIGHT, MAX_CATEGORIES, axis_number
from app.ui.export_dialog import ExportDialog
from app.ui.main_window import MainWindow

TODAY = date(2026, 4, 20)


@pytest.fixture
def statistics(conn):
    return StatisticsService(conn)


@pytest.fixture
def exporter(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(csv_export, "EXPORT_DIR", tmp_path / "exports")
    return CsvExportService(conn)


@pytest.fixture
def window(qtbot, conn, exporter):
    created = MainWindow(conn)
    qtbot.addWidget(created)
    created.show()
    return created


@pytest.fixture
def random_entries(ledger, entry):
    """跨四个月的随机账目，含两种币种和变化的汇率。"""
    rng = random.Random(4)
    for i in range(300):
        if i % 50 == 0:
            ledger.set_rate(f"1.{rng.randrange(700, 999)}")
        income = rng.random() < 0.2
        name = rng.choice(
            ("工资", "生活费") if income else ("餐饮", "交通", "学习", "房租")
        )
        ledger.add_transaction(
            entry(
                name,
                kind="income" if income else "expense",
                amount=f"{rng.randrange(1, 90000) / 100:.2f}",
                currency=rng.choice(("PLN", "CNY")),
                occurred_on=str(date(2026, 1, 15) + timedelta(rng.randrange(100))),
            )
        )


def read_csv(path, delimiter=","):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file, delimiter=delimiter))


def csv_total(rows, kind):
    amounts = [r["折合 PLN"].replace(",", ".") for r in rows if r["类型"] == kind]
    return int(sum(map(Decimal, amounts)) * 100)


# ---- 合计一致 ----


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (None, None),
        ("2026-02-01", "2026-02-28"),
        ("2026-01-20", "2026-03-05"),
        ("2026-03-10", "2026-03-10"),
    ],
)
@pytest.mark.parametrize("separator", list(Separator))
def test_list_charts_and_csv_agree(
    ledger, statistics, exporter, random_entries, start, end, separator
):
    """验收标准 5：同一时间段内，列表、图表、CSV 合计完全相同。"""
    view = ledger.search(TransactionFilter(start=start, end=end))
    report = statistics.report(start, end, today=TODAY)
    exported = exporter.export(TransactionFilter(start=start, end=end), separator)
    rows = read_csv(exported.path, separator.value)

    assert len(rows) == report.count == exported.count == len(view.transactions) > 0
    assert (
        view.expense_pln
        == report.expense
        == sum(c.amount for c in report.categories)
        == sum(m.expense for m in report.months)
        == sum(d.expense for d in report.days)
        == exported.expense_pln
        == csv_total(rows, "支出")
    )
    assert (
        view.income_pln
        == report.income
        == sum(m.income for m in report.months)
        == exported.income_pln
        == csv_total(rows, "收入")
    )


def test_drawn_bars_match_report(window, random_entries):
    """核对图上实际画出的长度，而不只是准备好的数据。"""
    window.open_page(window.statistics)
    window.statistics.dates.preset.setCurrentText("全部日期")
    report = window.statistics.category_chart.report

    def drawn(chart, size):
        return [round(getattr(p, size)() * 100) for p in chart.axes.patches]

    assert drawn(window.statistics.category_chart, "get_width") == [
        c.amount for c in report.categories
    ]
    assert drawn(window.statistics.month_chart, "get_height") == [
        *(m.income for m in report.months),
        *(m.expense for m in report.months),
    ]
    line = window.statistics.daily_chart.axes.lines[0]  # 超过 62 天时为折线
    assert [round(y * 100) for y in line.get_ydata()] == [
        d.expense for d in report.days
    ]


# ---- 统计 ----


def test_report_contents(ledger, statistics, entry):
    ledger.add_transaction(entry("餐饮", amount="30", occurred_on="2026-02-27"))
    ledger.add_transaction(entry("房租", amount="60", occurred_on="2026-04-10"))
    ledger.add_transaction(entry("餐饮", amount="0.10", occurred_on="2026-04-10"))
    ledger.add_transaction(
        entry("工资", kind="income", amount="500", occurred_on="2026-04-12")
    )
    report = statistics.report(None, None, today=TODAY)
    assert [(c.category.name, c.amount, c.share) for c in report.categories] == [
        ("房租", 6000, "66.6%"),
        ("餐饮", 3010, "33.4%"),
    ]
    assert [(m.month, m.income, m.expense) for m in report.months] == [
        ("2026-02", 0, 3000),
        ("2026-03", 0, 0),
        ("2026-04", 50000, 6010),
    ]
    # 从最早账目所在月的 1 日到今天，中间没有支出的日子为 0
    assert (report.days[0].day, report.days[-1].day) == (date(2026, 2, 1), TODAY)
    assert len(report.days) == 28 + 31 + 20


def test_report_day_range(ledger, statistics, entry):
    """不画还没到的日子；但日期在今天之后的账目必须算进去。"""

    def days(start, end):
        result = statistics.report(start, end, today=TODAY).days
        return str(result[0].day), str(result[-1].day)

    ledger.add_transaction(entry(occurred_on="2026-04-10"))
    assert days("2026-04-01", "2026-04-30") == ("2026-04-01", "2026-04-20")
    assert days("2026-04-05", "2026-04-12") == ("2026-04-05", "2026-04-12")
    assert days("1900-01-01", "9999-12-31") == ("2026-04-01", "2026-04-20")
    ledger.add_transaction(entry(occurred_on="2026-04-28"))
    assert days("2026-04-01", "2026-04-30") == ("2026-04-01", "2026-04-28")


def test_empty_and_invalid_range(statistics):
    report = statistics.report("2026-04-01", "2026-04-30")
    assert (report.count, report.categories, report.months, report.days) == (
        0,
        [],
        [],
        [],
    )
    with pytest.raises(ValidationError, match="不能晚于"):
        statistics.report("2026-05-01", "2026-04-01")


# ---- 统计页 ----


@pytest.fixture
def page(window):
    window.open_page(window.statistics)
    return window.statistics


def show_all(page):
    page.dates.preset.setCurrentText("全部日期")
    page.refresh()


def show_april(page):
    page.dates.preset.setCurrentText("自定义")
    page.dates.start.setDate(QDate(2026, 4, 1))
    page.dates.end.setDate(QDate(2026, 4, 30))


def chart_texts(chart):
    chart.draw()
    return [t.get_text() for t in chart.axes.texts]


def test_page_empty(page):
    for chart in page.charts:
        assert chart_texts(chart) == ["这段时间没有可显示的数据"]
    assert page.summary.text().startswith("共 0 笔")


def test_page_income_only(page, ledger, entry):
    ledger.add_transaction(entry("工资", kind="income", amount="5"))
    show_april(page)
    assert "没有可显示" in chart_texts(page.daily_chart)[0]
    assert "5.00" in chart_texts(page.month_chart)


def test_page_invalid_custom_range(page):
    page.dates.preset.setCurrentText("自定义")
    page.dates.start.setDate(page.dates.end.date().addDays(1))
    assert page.error.isVisible() and "不能晚于" in page.error.text()


def test_page_summary_equals_list_page(window, page, random_entries):
    show_all(page)
    window.open_page(window.transactions)
    window.transactions.preset.setCurrentText("全部日期")
    assert page.summary.text() == window.transactions.summary.text()


def test_small_categories_are_merged(page, ledger, entry, qtbot):
    for i in range(10):
        category = ledger.add_category(f"分类{i}", "expense")
        ledger.add_transaction(entry(category_id=category.id, amount=str(100 - i)))
    show_all(page)
    bars = page.category_chart.bars()
    assert len(bars) == MAX_CATEGORIES
    assert bars[-1][:2] == ("其余 3 类", 9300 + 9200 + 9100)
    assert "分类9 91.00 PLN" in page.category_chart.describe(MAX_CATEGORIES - 1)
    assert sum(amount for _, amount, _ in bars) == page.category_chart.report.expense


def test_hover_shows_exact_amount(page, ledger, entry):
    ledger.add_transaction(entry("餐饮", amount="12.34"))
    ledger.add_transaction(entry("交通", amount="5"))
    show_april(page)
    assert page.category_chart.describe(0) == "餐饮：12.34 PLN\n71.2%"
    assert "支出 17.34 PLN" in page.month_chart.describe(0)
    chart = page.daily_chart
    chart.draw()
    x = chart.axes.patches[9].get_x() + 0.3  # 4 月 10 日
    event = SimpleNamespace(inaxes=chart.axes, xdata=x, ydata=1)
    chart._hover(event)
    assert chart.describe(chart._hovered) == "2026-04-10：17.34 PLN"
    assert chart._line.get_visible()
    chart._leave()
    assert not chart._line.get_visible()


def test_special_characters_in_category(page, ledger, entry, recwarn):
    """名称含 $、^、波兰语字母时照原样显示，不当作公式，也不缺字。"""
    category = ledger.add_category("a$x^2$ Żółć", "expense")
    ledger.add_transaction(entry(category_id=category.id))
    show_all(page)
    page.category_chart.draw()
    [label] = page.category_chart.axes.get_yticklabels()
    assert label.get_text() == "a$x^2$ Żółć" and not label.get_parse_math()
    assert not [w for w in recwarn if "missing" in str(w.message)]


def test_charts_follow_dark_appearance(qtbot, page, ledger, entry):
    """停在统计页时切换外观也要跟随；样式表会影响通知方式，须按真实情况加载。"""
    program.create_app()
    ledger.add_transaction(entry())
    show_all(page)
    original = QApplication.palette()
    dark = QPalette(original)
    dark.setColor(QPalette.ColorRole.Window, QColor("#1e1e1e"))
    try:
        QApplication.setPalette(dark)
        for chart in page.charts:
            qtbot.waitUntil(lambda c=chart: c.figure.get_facecolor()[0] < 0.2)
            assert chart.colors["text"] != LIGHT["text"]
    finally:
        QApplication.setPalette(original)


def test_axis_numbers():
    assert [axis_number(v) for v in (0, 0.5, 5, 1500, 300000)] == [
        "0",
        "0.5",
        "5",
        "1 500",
        "300 000",
    ]


def test_matplotlib_cache_stays_in_project():
    import matplotlib

    assert matplotlib.get_configdir() == str(CACHE_DIR / "matplotlib")


# ---- CSV ----


def test_csv_bytes(ledger, exporter, entry):
    ledger.set_rate("1.90")
    ledger.add_transaction(entry(amount="100", currency="CNY", note='含,逗号;和"引号"'))
    comma = exporter.export(TransactionFilter(), Separator.COMMA).path.read_bytes()
    assert comma.startswith(b"\xef\xbb\xbf")  # BOM，Excel 才能认出中文
    text = comma.decode("utf-8-sig")
    assert text.splitlines()[1] == (
        '2026-04-10,支出,餐饮,100.00,CNY,52.63,1.90,"含,逗号;和""引号"""'
    )
    assert text.count("\r\n") == 2
    semicolon = exporter.export(TransactionFilter(), Separator.SEMICOLON).path
    [row] = read_csv(semicolon, ";")
    assert (row["金额"], row["折合 PLN"]) == ("100,00", "52,63")
    assert row["记账时汇率（1 PLN = x CNY）"] == "1,90"
    assert row["备注"] == '含,逗号;和"引号"'


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("=1+1", "'=1+1"),
        ("+48 123", "'+48 123"),
        ("-5", "'-5"),
        ("@SUM(A1)", "'@SUM(A1)"),
        ("  =1", "'  =1"),
        ("＝1", "'＝1"),
        ("午饭 = 好吃", "午饭 = 好吃"),
        ("", ""),
    ],
)
def test_formula_text_is_neutralised(text, expected):
    assert safe_text(text) == expected


def test_csv_escapes_note_and_category(ledger, exporter, entry):
    category = ledger.add_category("=危险", "expense")
    ledger.add_transaction(entry(category_id=category.id, note="=HYPERLINK(1)"))
    [row] = read_csv(exporter.export(TransactionFilter(), Separator.COMMA).path)
    assert (row["分类"], row["备注"]) == ("'=危险", "'=HYPERLINK(1)")


def test_csv_respects_filter_and_never_overwrites(ledger, exporter, entry):
    ledger.add_transaction(entry(note="甲"))
    ledger.add_transaction(entry("交通", note="乙"))
    paths = set()
    for _ in range(3):
        result = exporter.export(TransactionFilter(keyword="乙"), Separator.COMMA)
        assert [r["备注"] for r in read_csv(result.path)] == ["乙"]
        paths.add(result.path)
    assert len(paths) == 3


def test_csv_empty_and_outside_project(conn, ledger, exporter, entry, monkeypatch):
    with pytest.raises(ValidationError, match="没有账目"):
        exporter.export(TransactionFilter(), Separator.COMMA)
    ledger.add_transaction(entry())
    monkeypatch.setattr(csv_export, "EXPORT_DIR", CACHE_DIR.parent.parent / "outside")
    with pytest.raises(ValueError, match="项目目录以外"):
        exporter.export(TransactionFilter(), Separator.COMMA)


def test_export_from_page(window, ledger, entry, monkeypatch):
    page = window.transactions
    window.open_page(page)
    assert not page.export_button.isEnabled()  # 没有账目时不能导出
    today = date.today().isoformat()
    ledger.add_transaction(entry(note="甲", occurred_on=today))
    ledger.add_transaction(entry(note="乙", occurred_on=today))
    page.refresh()
    results = []

    def fake_exec(dialog):
        dialog.separator.setCurrentIndex(1)
        dialog.save_button.click()

    monkeypatch.setattr(ExportDialog, "exec", fake_exec)
    monkeypatch.setattr(transactions, "show_result", lambda _p, r: results.append(r))
    page.keyword.setText("甲")  # 刚输入、列表还没来得及刷新
    page.export_button.click()
    [result] = results
    assert [r["备注"] for r in read_csv(result.path, ";")] == ["甲"]
    assert page.model.rowCount() == 1


def test_export_failure_is_reported(qtbot, ledger, exporter, entry, monkeypatch):
    ledger.add_transaction(entry())

    def fail(*_args):
        raise OSError("磁盘已满")

    monkeypatch.setattr(CsvExportService, "_write", staticmethod(fail))
    dialog = ExportDialog(exporter, TransactionFilter(), 1)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.save_button.click()
    assert dialog.isVisible() and "磁盘已满" in dialog.error.text()
    assert dialog.result_info is None
