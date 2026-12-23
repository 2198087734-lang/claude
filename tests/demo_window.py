"""用虚构数据打开真实窗口，不接触正式数据库 data/finance.db。

.venv/bin/python tests/demo_window.py           试用；数据存于 .cache/demo/，重开仍在
.venv/bin/python tests/demo_window.py --reset   清空试用数据后重新开始
.venv/bin/python tests/demo_window.py --db 名称  使用另一份试用数据（.cache/demo/名称.db）
.venv/bin/python tests/demo_window.py --check   自动截图并用 1 万条账目测速，随后退出
"""

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path
from time import perf_counter

STARTED = perf_counter()
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest

import main as program
from app.db.connection import connect, transaction
from app.db.schema import initialize
from app.models import TransactionInput
from app.services import csv_export
from app.services.backup import BackupService
from app.services.budget import BudgetService
from app.services.ledger import LedgerService
from app.ui.main_window import MainWindow
from app.ui.restore_dialog import RestoreDialog
from app.ui.settings_page import CategoryDialog
from app.ui.transaction_dialog import TransactionDialog

FOLDER = ROOT / ".cache" / "demo"
csv_export.EXPORT_DIR = FOLDER / "exports"  # 虚构数据不混入正式导出目录
SAMPLES = (
    (0, "餐饮", "23,50", "PLN", "Żabka 午饭"),
    (0, "交通", "4.40", "PLN", "公交票"),
    (1, "学习", "100", "CNY", "网上买书（虚构）"),
    (2, "生活费", "3800", "CNY", "家里转账"),
    (3, "日用品", "56.99", "PLN", "Rossmann 洗发水"),
    (5, "房租", "1500", "PLN", ""),
    (35, "娱乐", "32", "PLN", "电影"),
    (40, "奖学金", "900", "PLN", ""),
)


def create(path: Path, copies: int = 1) -> None:
    """新建虚构数据库；已存在时不改动。"""
    if path.exists():
        return
    conn = connect(path)
    initialize(conn)
    ledger = LedgerService(conn)
    ledger.set_rate("1.90")
    categories = {c.name: c for c in ledger.list_categories()}
    with transaction(conn):
        for i in range(copies):
            for days, name, amount, currency, note in SAMPLES:
                category = categories[name]
                ledger.add_transaction(
                    TransactionInput(
                        (date.today() - timedelta(days=days + i % 300)).isoformat(),
                        category.kind.value,
                        amount,
                        currency,
                        category.id,
                        note,
                    )
                )
    conn.close()


def capture(widget, name: str) -> None:
    QTest.qWaitForWindowExposed(widget)
    QTest.qWait(300)
    path = FOLDER / f"{name}.png"
    assert widget.grab().save(str(path))
    print(f"截图：{path.relative_to(ROOT)}")


def open_statistics(window: MainWindow, preset: str) -> None:
    window.open_page(window.statistics)
    window.statistics.dates.preset.setCurrentText(preset)
    for chart in window.statistics.charts:
        chart.draw()  # 图表平时延迟绘制，测速时要算进去


def check() -> int:
    small, large = FOLDER / "check.db", FOLDER / "check-10000.db"
    for path in (small, large):
        path.unlink(missing_ok=True)
    create(small)
    create(large, copies=1250)

    started = perf_counter()
    app = program.create_app()
    conn = connect(large)
    initialize(conn)
    window = MainWindow(conn)
    window.show()
    QTest.qWaitForWindowExposed(window)
    app.processEvents()
    startup = perf_counter() - started + IMPORTS
    print(f"Qt 平台：{app.platformName()}")
    print(f"1 万条账目，启动到窗口显示（含导入）：{startup:.2f} 秒")

    page, slowest = window.transactions, 0.0
    open_statistics(window, "全部日期")
    capture(window, "statistics-10000")
    BudgetService(conn).set_budget(f"{date.today():%Y-%m}", "3000", "1500")
    for name, change in (
        ("预算页", lambda: window.open_page(window.budget)),
        ("首页", lambda: window.open_page(window.dashboard)),
        ("统计页，本月", lambda: open_statistics(window, "本月")),
        ("统计页，全部日期", lambda: open_statistics(window, "全部日期")),
        ("账目页", lambda: window.open_page(page)),
        ("全部日期", lambda: page.preset.setCurrentText("全部日期")),
        ("支出", lambda: page.kind.setCurrentText("支出")),
        ("分类", lambda: page.category.setCurrentText("支出 · 餐饮")),
        ("取消分类", lambda: page.category.setCurrentIndex(0)),
        ("币种", lambda: page.currency.setCurrentText("CNY")),
        ("重置后全部", lambda: page.reset_filters() or page.preset.setCurrentIndex(3)),
        ("关键词", lambda: page.keyword.setText("żabka") or page.refresh()),
    ):
        started = perf_counter()
        change()
        window.repaint()
        elapsed = perf_counter() - started
        slowest = max(slowest, elapsed)
        print(f"  {name}：{page.model.rowCount()} 笔，{elapsed:.3f} 秒")
    window.close()
    conn.close()

    conn = connect(small)
    ledger, budgets = LedgerService(conn), BudgetService(conn)
    window = MainWindow(conn)
    window.show()
    capture(window, "home-no-budget")
    window.close()
    month = f"{date.today():%Y-%m}"
    ids = {c.name: c.id for c in ledger.list_categories()}
    for scheme in (Qt.ColorScheme.Light, Qt.ColorScheme.Dark):
        app.styleHints().setColorScheme(scheme)
        suffix = scheme.name.lower()
        budgets.set_budget(month, "3000", "1500")
        budgets.set_category_budget(month, ids["餐饮"], "600")
        budgets.set_category_budget(month, ids["学习"], "40")
        window = MainWindow(conn)
        window.show()
        capture(window, f"home-{suffix}")
        window.open_page(window.budget)
        window.budget.table.selectRow(0)
        capture(window, f"budget-{suffix}")
        budgets.set_budget(month, "1520", "1500")
        window.open_page(window.dashboard)
        capture(window, f"home-overspent-{suffix}")
        window.open_page(window.transactions)
        window.transactions.preset.setCurrentText("全部日期")
        window.transactions.table.selectRow(2)
        capture(window, f"transactions-{suffix}")
        dialog = TransactionDialog(ledger, parent=window)
        dialog.show()
        capture(dialog, f"dialog-empty-{suffix}")
        dialog.amount.setText("100")
        dialog.currency.setCurrentText("CNY")
        dialog.date.setDate(QDate.currentDate().addDays(2))
        dialog.save_button.click()
        capture(dialog, f"dialog-error-{suffix}")
        dialog.reject()
        for name, preset in (("month", "本月"), ("all", "全部日期")):
            open_statistics(window, preset)
            capture(window, f"statistics-{name}-{suffix}")
        window.open_page(window.settings)
        window.settings.backup_now()
        window.settings.table.selectRow(9)
        capture(window, f"settings-{suffix}")
        category = CategoryDialog(ledger, window.settings.selected(), window)
        category.show()
        capture(category, f"category-{suffix}")
        category.reject()
        chooser = RestoreDialog(BackupService(conn).list_backups(), window)
        chooser.show()
        capture(chooser, f"restore-{suffix}")
        chooser.reject()
        window.close()
    # 停在统计页时切换外观，图表必须跟随
    window = MainWindow(conn)
    window.show()
    open_statistics(window, "本月")
    for scheme in (Qt.ColorScheme.Light, Qt.ColorScheme.Dark):
        app.styleHints().setColorScheme(scheme)
        capture(window, f"statistics-switched-{scheme.name.lower()}")
        for chart in window.statistics.charts:
            is_dark = chart.figure.get_facecolor()[0] < 0.5
            assert is_dark == (scheme is Qt.ColorScheme.Dark), "图表没有跟随外观"
    window.close()
    conn.close()
    passed = startup <= 3 and slowest <= 0.5
    print("检查通过" if passed else "检查失败：超过第 9 节的性能目标")
    return 0 if passed else 1


IMPORTS = perf_counter() - STARTED

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--db", default="demo")
    options = parser.parse_args()
    if options.check:
        sys.exit(check())
    demo = FOLDER / f"{options.db}.db"
    if options.reset:
        demo.unlink(missing_ok=True)
    create(demo)
    sys.exit(program.main(demo))
