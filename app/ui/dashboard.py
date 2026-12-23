"""首页：今日剩余可用、它的计算依据，以及本月概况。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.money import format_money
from app.services.budget import AllowanceStatus, BudgetService, Dashboard
from app.services.ledger import LedgerService
from app.ui.common import set_tone
from app.ui.transaction_dialog import TransactionDialog

WEEKDAYS = "一二三四五六日"


class DashboardPage(QWidget):
    budget_requested = Signal()  # 用户点了“去设置预算”

    def __init__(
        self,
        budgets: BudgetService,
        ledger: LedgerService,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._budgets = budgets
        self._ledger = ledger

        title = QLabel("首页")
        title.setObjectName("title")
        self.date = QLabel()
        self.date.setObjectName("hint")
        self.add_button = QPushButton("新增账目")
        self.add_button.setShortcut(QKeySequence.StandardKey.New)
        self.add_button.setToolTip("快捷键：⌘N")
        header = QHBoxLayout()
        header.addWidget(title)
        header.addWidget(self.date, alignment=Qt.AlignmentFlag.AlignBottom)
        header.addStretch(1)
        header.addWidget(self.add_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(14)
        layout.addLayout(header)
        layout.addWidget(self._build_today())
        layout.addWidget(self._build_month())
        layout.addStretch(1)

        self.add_button.clicked.connect(self.add)
        self.budget_button.clicked.connect(self.budget_requested)
        self.refresh()

    def _build_today(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        self.caption = QLabel("今日剩余可用")
        self.available = QLabel()
        self.available.setObjectName("big")
        self.message = QLabel()
        self.message.setObjectName("message")
        self.quota = QLabel()
        self.formula = QLabel()
        self.formula.setObjectName("hint")
        self.formula.setWordWrap(True)
        self.future = QLabel()
        self.future.setObjectName("hint")
        self.future.setWordWrap(True)
        self.budget_button = QPushButton("去设置预算")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(8)
        for label in (
            self.caption,
            self.available,
            self.message,
            self.quota,
            self.formula,
            self.future,
        ):
            layout.addWidget(label)
        layout.addWidget(self.budget_button, alignment=Qt.AlignmentFlag.AlignLeft)
        return card

    def _build_month(self) -> QGroupBox:
        self.month_box = QGroupBox()
        grid = QGridLayout(self.month_box)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(2, 1)
        self.month_values: dict[str, QLabel] = {}
        self.month_notes: dict[str, QLabel] = {}
        names = (
            "月总预算",
            "收入合计",
            "支出合计",
            "固定支出",
            "日常支出",
            "日常预算剩余",
        )
        for row, name in enumerate(names):
            value, note = QLabel(), QLabel()
            note.setObjectName("hint")
            value.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            grid.addWidget(QLabel(name), row, 0)
            grid.addWidget(value, row, 1)
            grid.addWidget(note, row, 2)
            self.month_values[name], self.month_notes[name] = value, note
        self.category_alert = QLabel()
        self.category_alert.setObjectName("error")
        self.category_alert.setWordWrap(True)
        grid.addWidget(self.category_alert, len(names), 0, 1, 3)
        return self.month_box

    def refresh(self) -> None:
        state = self._budgets.dashboard()
        self.date.setText(f"{state.today}　周{WEEKDAYS[state.today.weekday()]}")
        self._show_today(state)
        self._show_month(state)

    def _show_today(self, state: Dashboard) -> None:
        allowance, overview = state.allowance, state.overview
        has_budget = allowance.status is not AllowanceStatus.NO_BUDGET
        is_over = has_budget and allowance.status is not AllowanceStatus.NORMAL
        # 未设置预算时只提示去设置，不显示 0
        for label in (self.caption, self.available, self.quota, self.formula):
            label.setVisible(has_budget)
        self.budget_button.setVisible(not has_budget)
        self.message.setVisible(not has_budget or is_over)
        self.message.setText(allowance.message)
        set_tone(self.message, "bad" if is_over else "")
        self.future.setVisible(has_budget and state.daily_after_today > 0)
        if not has_budget:
            return

        self.available.setText(format_money(allowance.available))
        set_tone(self.available, "bad" if is_over else "good")
        self.quota.setText(
            f"今日额度 {format_money(allowance.daily_quota)}　"
            f"今日日常支出 {format_money(state.daily_today)}"
        )
        pool = format_money(overview.daily_pool)
        before = format_money(state.daily_before_today)
        if allowance.status is AllowanceStatus.MONTH_OVERSPENT:
            self.formula.setText(
                f"日常预算池 {pool}，截至昨日的日常支出 {before}，已经超出，今日额度为 0"
            )
        else:
            self.formula.setText(
                f"今日额度 =（日常预算池 {pool} − 截至昨日的日常支出 {before}）"
                f"÷ 剩余 {state.days_left} 天（含今天）"
            )
        self.future.setText(
            f"另有 {format_money(state.daily_after_today)} 日常支出的日期在今天之后，"
            "到当天才计入今日额度"
        )

    def _show_month(self, state: Dashboard) -> None:
        overview, budget = state.overview, state.overview.budget
        self.month_box.setTitle(f"本月概况（{overview.month}）")
        values = {
            "月总预算": "未设置" if budget is None else format_money(budget.total),
            "收入合计": format_money(overview.income),
            "支出合计": format_money(overview.expense),
            "固定支出": format_money(overview.fixed_spent),
            "日常支出": format_money(overview.daily_spent),
            "日常预算剩余": "未设置"
            if budget is None
            else format_money(overview.daily_left),
        }
        notes = {"收入合计": "收入不会提高每日额度"}
        if budget is not None:
            notes["固定支出"] = f"预留 {format_money(budget.fixed_reserve)}"
            if overview.fixed_over:
                notes["固定支出"] += (
                    f"，超出的 {format_money(overview.fixed_over)} 从日常预算中扣除"
                )
            notes["日常支出"] = f"日常预算池 {format_money(overview.daily_pool)}"
            if overview.daily_left < 0:
                notes["日常预算剩余"] = "已超支"
        if state.daily_after_today:
            text = f"含今天之后的 {format_money(state.daily_after_today)}"
            notes["日常支出"] = "，".join(filter(None, (notes.get("日常支出"), text)))
        for name, label in self.month_values.items():
            label.setText(values[name])
            self.month_notes[name].setText(notes.get(name, ""))
        is_over = budget is not None and overview.daily_left < 0
        set_tone(self.month_values["日常预算剩余"], "bad" if is_over else "")

        over = [
            f"{usage.category.name} 超支 {format_money(-usage.left)}"
            for usage in overview.categories
            if usage.left is not None and usage.left < 0
        ]
        self.category_alert.setText("分类预算提示：" + "，".join(over))
        self.category_alert.setVisible(bool(over))

    def add(self) -> None:
        dialog = TransactionDialog(self._ledger, parent=self)
        dialog.exec()
        dialog.deleteLater()
        self.refresh()
