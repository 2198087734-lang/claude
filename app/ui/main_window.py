"""主窗口与侧边导航。"""

import sqlite3
from datetime import date

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QMainWindow,
    QStackedWidget,
    QWidget,
)

from app.services.backup import BackupError, BackupService
from app.services.budget import BudgetService
from app.services.csv_export import CsvExportService
from app.services.ledger import LedgerService
from app.services.statistics import StatisticsService
from app.ui.budget_page import BudgetPage
from app.ui.common import warn
from app.ui.dashboard import DashboardPage
from app.ui.settings_page import SettingsPage
from app.ui.statistics_page import StatisticsPage
from app.ui.transactions import TransactionsPage


class MainWindow(QMainWindow):
    def __init__(self, conn: sqlite3.Connection) -> None:
        super().__init__()
        self.setWindowTitle("个人财务管理")
        self.resize(1080, 700)
        self._backups = BackupService(conn)
        ledger, budgets = LedgerService(conn), BudgetService(conn)
        self.dashboard = DashboardPage(budgets, ledger)
        self.transactions = TransactionsPage(ledger, CsvExportService(conn))
        self.budget = BudgetPage(budgets)
        self.statistics = StatisticsPage(StatisticsService(conn))
        self.settings = SettingsPage(ledger, self._backups)

        self.navigation = QListWidget()
        self.navigation.setObjectName("navigation")
        self.navigation.setFixedWidth(140)
        self.pages = QStackedWidget()
        for name, page in (
            ("首页", self.dashboard),
            ("账目", self.transactions),
            ("预算", self.budget),
            ("统计", self.statistics),
            ("设置", self.settings),
        ):
            self.navigation.addItem(name)
            self.pages.addWidget(page)

        content = QWidget()
        layout = QHBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.navigation)
        layout.addWidget(self.pages, stretch=1)
        self.setCentralWidget(content)

        self.navigation.setCurrentRow(0)
        self.navigation.currentRowChanged.connect(self._show_page)
        self.dashboard.budget_requested.connect(self._open_current_budget)

        # 程序整夜开着时，过了零点自动换成新一天的额度
        self._today = date.today()
        self._clock = QTimer(self)
        self._clock.setInterval(30_000)
        self._clock.timeout.connect(self.check_date)
        self._clock.start()

    def open_page(self, page: QWidget) -> None:
        self.navigation.setCurrentRow(self.pages.indexOf(page))

    def check_date(self) -> None:
        if date.today() != self._today:
            self._today = date.today()
            self.dashboard.refresh()
            try:
                self._backups.backup_daily()
            except BackupError as error:
                warn(self, "今天的自动备份没有成功", str(error))

    def _open_current_budget(self) -> None:
        self.budget.show_month(f"{date.today():%Y-%m}")
        self.open_page(self.budget)
        self.budget.total.setFocus()

    def _show_page(self, row: int) -> None:
        self.pages.setCurrentIndex(row)
        self.pages.currentWidget().refresh()  # 其他页可能刚改过账目、分类或预算
