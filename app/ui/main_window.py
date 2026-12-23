"""主窗口与侧边导航。"""

import sqlite3

from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QMainWindow,
    QStackedWidget,
    QWidget,
)

from app.services.ledger import LedgerService
from app.ui.settings_page import SettingsPage
from app.ui.transactions import TransactionsPage


class MainWindow(QMainWindow):
    def __init__(self, conn: sqlite3.Connection) -> None:
        super().__init__()
        self.setWindowTitle("个人财务管理")
        self.resize(1080, 700)
        ledger = LedgerService(conn)
        self.transactions = TransactionsPage(ledger)
        self.settings = SettingsPage(ledger)

        self.navigation = QListWidget()
        self.navigation.setObjectName("navigation")
        self.navigation.setFixedWidth(140)
        self.pages = QStackedWidget()
        for name, page in (("账目", self.transactions), ("设置", self.settings)):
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

    def _show_page(self, row: int) -> None:
        self.pages.setCurrentIndex(row)
        self.pages.currentWidget().refresh()  # 另一页可能刚改过分类或汇率
