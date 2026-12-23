"""预算页：按月设置总预算、固定支出预留和分类预算。"""

from datetime import date, timedelta

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.models import ValidationError
from app.money import format_minor, format_money
from app.services.budget import BudgetService, CategoryUsage, month_range
from app.ui.common import category_label, error_label, set_tone, show_error

OVER_COLOR = QColor("#d64545")


def shift_month(month: str, step: int) -> str:
    """上一个月（step=-1）或下一个月（step=1）。"""
    first, last = month_range(month)
    target = (first if step < 0 else last) + timedelta(days=step)
    return f"{target:%Y-%m}"


class CategoryBudgetDialog(QDialog):
    """设置一个分类在某月的预算；金额留空表示取消该分类的预算。"""

    def __init__(
        self,
        budgets: BudgetService,
        month: str,
        usage: CategoryUsage,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._budgets, self._month, self._usage = budgets, month, usage
        self.setWindowTitle("设置分类预算")
        self.setMinimumWidth(380)
        self.amount = QLineEdit()
        self.amount.setPlaceholderText("留空表示不设预算")
        if usage.budget is not None:
            self.amount.setText(format_minor(usage.budget))
        self.error = error_label()
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow("月份", QLabel(month))
        form.addRow("分类", QLabel(category_label(usage.category)))
        form.addRow("预算（PLN）", self.amount)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setAutoDefault(False)
        self.save_button = QPushButton("保存")
        self.save_button.setDefault(True)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error)
        layout.addLayout(buttons)
        self.save_button.clicked.connect(self._save)
        self.cancel_button.clicked.connect(self.reject)
        self.amount.setFocus()

    def _save(self) -> None:
        category_id = self._usage.category.id
        try:
            if self.amount.text().strip():
                self._budgets.set_category_budget(
                    self._month, category_id, self.amount.text()
                )
            else:
                self._budgets.remove_category_budget(self._month, category_id)
        except ValidationError as error:
            show_error(self.error, str(error))
            return
        self.accept()


class BudgetPage(QWidget):
    HEADERS = ("分类", "归类", "预算", "已支出", "剩余")

    def __init__(self, budgets: BudgetService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._budgets = budgets
        self.month = f"{date.today():%Y-%m}"

        title = QLabel("预算")
        title.setObjectName("title")
        self.previous_button = QPushButton("上个月")
        self.month_label = QLabel()
        self.month_label.setObjectName("summary")
        self.next_button = QPushButton("下个月")
        self.current_button = QPushButton("回到本月")
        header = QHBoxLayout()
        header.addWidget(title)
        header.addStretch(1)
        for widget in (
            self.previous_button,
            self.month_label,
            self.next_button,
            self.current_button,
        ):
            header.addWidget(widget)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        layout.addLayout(header)
        layout.addWidget(self._build_total())
        layout.addWidget(self._build_categories(), stretch=1)

        self.previous_button.clicked.connect(
            lambda: self.show_month(shift_month(self.month, -1))
        )
        self.next_button.clicked.connect(
            lambda: self.show_month(shift_month(self.month, 1))
        )
        self.current_button.clicked.connect(
            lambda: self.show_month(f"{date.today():%Y-%m}")
        )
        self.refresh()

    def _build_total(self) -> QGroupBox:
        box = QGroupBox("月预算")
        self.total, self.reserve = QLineEdit(), QLineEdit()
        self.total.setPlaceholderText("例如 3000")
        self.reserve.setPlaceholderText("例如 1500，没有填 0")
        for editor in (self.total, self.reserve):
            editor.setFixedWidth(170)
        self.save_button = QPushButton("保存预算")
        row = QHBoxLayout()
        for widget in (
            QLabel("月总预算（PLN）"),
            self.total,
            QLabel("固定支出预留（PLN）"),
            self.reserve,
            self.save_button,
        ):
            row.addWidget(widget)
        row.addStretch(1)
        self.error = error_label()
        self.status = QLabel()
        self.status.setWordWrap(True)
        note = QLabel(
            "固定支出预留用于房租、水电网费等，不占日常额度。"
            "日常预算池 = 月总预算 − 固定支出预留与实际固定支出中较大的一个。"
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        layout = QVBoxLayout(box)
        layout.addLayout(row)
        layout.addWidget(self.error)
        layout.addWidget(self.status)
        layout.addWidget(note)
        self.save_button.clicked.connect(self.save)
        self.total.returnPressed.connect(self.save)
        self.reserve.returnPressed.connect(self.save)
        return box

    def _build_categories(self) -> QGroupBox:
        box = QGroupBox("分类预算（可选）")
        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 80), (2, 140), (3, 140), (4, 160)):
            self.table.setColumnWidth(column, width)
        for column in range(len(self.HEADERS)):
            self.table.horizontalHeaderItem(column).setTextAlignment(
                self._alignment(column)
            )
        self.edit_button = QPushButton("设置分类预算")
        self.category_note = QLabel()
        self.category_note.setObjectName("hint")
        self.category_note.setWordWrap(True)
        footer = QHBoxLayout()
        footer.addWidget(self.edit_button)
        footer.addWidget(self.category_note, stretch=1)
        layout = QVBoxLayout(box)
        layout.addWidget(self.table, stretch=1)
        layout.addLayout(footer)
        self.edit_button.clicked.connect(self.edit_category)
        self.table.itemDoubleClicked.connect(lambda: self.edit_category())
        self.table.itemSelectionChanged.connect(self._update_button)
        return box

    @staticmethod
    def _alignment(column: int) -> Qt.AlignmentFlag:
        side = (
            Qt.AlignmentFlag.AlignRight if column >= 2 else Qt.AlignmentFlag.AlignLeft
        )
        return side | Qt.AlignmentFlag.AlignVCenter

    # ---- 显示 ----

    def show_month(self, month: str) -> None:
        self.month = month
        self.refresh()

    def refresh(self) -> None:
        """重新读取当前月份，并把输入框恢复为已保存的金额。"""
        budget = self._budgets.get_budget(self.month)
        self.total.setText("" if budget is None else format_minor(budget.total))
        self.reserve.setText(
            "" if budget is None else format_minor(budget.fixed_reserve)
        )
        show_error(self.error, "")
        self._show_usage()

    def _show_usage(self, prefix: str = "") -> None:
        overview = self._budgets.month_overview(self.month)
        self.month_label.setText(self.month)
        self.current_button.setEnabled(self.month != f"{date.today():%Y-%m}")
        if overview.budget is None:
            self.status.setText("这个月尚未设置预算")
            set_tone(self.status, "")
        else:
            is_over = overview.daily_left < 0
            left = (
                f"日常预算已超支 {format_money(-overview.daily_left)}"
                if is_over
                else f"剩余 {format_money(overview.daily_left)}"
            )
            text = (
                f"{prefix}日常预算池 {format_money(overview.daily_pool)}，"
                f"整月日常支出 {format_money(overview.daily_spent)}，{left}"
            )
            if overview.fixed_over:
                text += (
                    f"。固定支出比预留多 {format_money(overview.fixed_over)}，"
                    "已从日常预算中扣除"
                )
            self.status.setText(text)
            set_tone(self.status, "bad" if is_over else "")
        self._show_categories(overview)

    def _show_categories(self, overview) -> None:
        selected = self.selected()
        # 停用的分类只有在当月有账目或预算时才列出
        self._usages = [
            usage
            for usage in overview.categories
            if not usage.category.is_disabled or usage.spent or usage.budget is not None
        ]
        self._has_budget = overview.budget is not None
        self.table.clearSelection()
        self.table.setRowCount(len(self._usages))
        for row, usage in enumerate(self._usages):
            is_over = usage.left is not None and usage.left < 0
            if usage.left is None:
                left = ""
            elif is_over:
                left = f"超支 {format_money(-usage.left)}"
            else:
                left = format_money(usage.left)
            texts = (
                category_label(usage.category),
                "固定" if usage.category.is_fixed else "日常",
                "未设置" if usage.budget is None else format_money(usage.budget),
                format_money(usage.spent),
                left,
            )
            for column, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setTextAlignment(self._alignment(column))
                if is_over and column == 4:
                    item.setForeground(OVER_COLOR)
                self.table.setItem(row, column, item)
            if selected is not None and usage.category.id == selected.category.id:
                self.table.selectRow(row)
        note = "分类预算只用于提醒，不影响每日额度。"
        if not self._has_budget:
            note = "请先保存月预算，再设置分类预算。"
        elif overview.category_budget_total > overview.budget.total:
            note += (
                f"目前合计 {format_money(overview.category_budget_total)}，"
                "已超过月总预算。"
            )
        self.category_note.setText(note)
        self._update_button()

    def selected(self) -> CategoryUsage | None:
        rows = self.table.selectionModel().selectedRows()
        return self._usages[rows[0].row()] if rows else None

    def _update_button(self) -> None:
        self.edit_button.setEnabled(self._has_budget and self.selected() is not None)

    # ---- 操作 ----

    def save(self) -> None:
        try:
            self._budgets.set_budget(self.month, self.total.text(), self.reserve.text())
        except ValidationError as error:
            show_error(self.error, str(error))
            return
        self.refresh()
        self._show_usage("已保存。")

    def edit_category(self) -> None:
        usage = self.selected()
        if usage is None or not self._has_budget:
            return
        dialog = CategoryBudgetDialog(self._budgets, self.month, usage, self)
        dialog.exec()
        dialog.deleteLater()
        self._show_usage()  # 不动上方尚未保存的输入
