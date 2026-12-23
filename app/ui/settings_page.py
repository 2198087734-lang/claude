"""设置页：当前汇率与分类管理。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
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

from app.models import Category, Kind, ValidationError
from app.money import format_rate
from app.services.ledger import LedgerService
from app.ui.common import KIND_NAMES, confirm, error_label, show_error, warn


class CategoryDialog(QDialog):
    """新增或编辑分类；已有分类的收支类型不能修改。"""

    def __init__(
        self,
        ledger: LedgerService,
        existing: Category | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._ledger = ledger
        self._existing = existing
        self.saved: Category | None = None
        self.setWindowTitle("新增分类" if existing is None else "编辑分类")
        self.setMinimumWidth(380)

        self.name = QLineEdit()
        self.kind = QComboBox()
        for kind, name in KIND_NAMES.items():
            self.kind.addItem(name, kind.value)
        self.fixed = QCheckBox("固定支出（如房租，不占日常额度）")
        self.error = error_label()
        if existing is not None:
            self.name.setText(existing.name)
            self.kind.setCurrentIndex(self.kind.findData(existing.kind.value))
            self.kind.setEnabled(False)
            self.fixed.setChecked(existing.is_fixed)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow("名称", self.name)
        form.addRow("类型", self.kind)
        form.addRow("", self.fixed)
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

        self.kind.currentIndexChanged.connect(self._sync_fixed)
        self.save_button.clicked.connect(self._save)
        self.cancel_button.clicked.connect(self.reject)
        self._sync_fixed()

    def _sync_fixed(self) -> None:
        is_expense = self.kind.currentData() == Kind.EXPENSE
        self.fixed.setEnabled(is_expense)
        if not is_expense:
            self.fixed.setChecked(False)

    def _save(self) -> None:
        name, is_fixed = self.name.text(), self.fixed.isChecked()
        existing = self._existing
        if (
            existing is not None
            and existing.is_fixed != is_fixed
            and self._ledger.category_is_used(existing.id)
            and not confirm(
                self,
                "确定修改“是否固定支出”吗？",
                "该分类已有账目。修改后，这些历史账目也会按新的归类计算，"
                "相关月份的日常额度会随之变化。",
                "修改",
            )
        ):
            return
        try:
            if existing is None:
                self.saved = self._ledger.add_category(
                    name, self.kind.currentData(), is_fixed=is_fixed
                )
            else:
                self.saved = self._ledger.update_category(
                    existing.id, name, is_fixed=is_fixed
                )
        except ValidationError as error:
            show_error(self.error, str(error))
            return
        self.accept()


class SettingsPage(QWidget):
    HEADERS = ("名称", "类型", "固定支出", "状态")

    def __init__(self, ledger: LedgerService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ledger = ledger
        title = QLabel("设置")
        title.setObjectName("title")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(title)
        layout.addWidget(self._build_rate())
        layout.addWidget(self._build_categories(), stretch=1)
        backup = QLabel(
            "自动备份功能尚未完成。在此之前，请不要只在这里保存重要的账目。"
        )
        backup.setObjectName("hint")
        layout.addWidget(backup)
        self.refresh()

    def _build_rate(self) -> QGroupBox:
        box = QGroupBox("汇率")
        self.rate = QLineEdit()
        self.rate.setFixedWidth(110)
        self.rate.setPlaceholderText("例如 1.90")
        self.rate_button = QPushButton("保存汇率")
        self.rate_status = QLabel()
        self.rate_status.setObjectName("hint")
        self.rate_error = error_label()
        row = QHBoxLayout()
        row.addWidget(QLabel("1 PLN ="))
        row.addWidget(self.rate)
        row.addWidget(QLabel("CNY"))
        row.addWidget(self.rate_button)
        row.addWidget(self.rate_status)
        row.addStretch(1)
        note = QLabel("只影响之后新增的账目，已有账目保留记账时的汇率。")
        note.setObjectName("hint")
        layout = QVBoxLayout(box)
        layout.addLayout(row)
        layout.addWidget(self.rate_error)
        layout.addWidget(note)
        self.rate_button.clicked.connect(self.save_rate)
        self.rate.returnPressed.connect(self.save_rate)
        return box

    def _build_categories(self) -> QGroupBox:
        box = QGroupBox("分类")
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
        header.setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)

        self.add_button = QPushButton("新增分类")
        self.edit_button = QPushButton("编辑")
        self.toggle_button = QPushButton("停用")
        self.delete_button = QPushButton("删除")
        buttons = QHBoxLayout()
        for button in (
            self.add_button,
            self.edit_button,
            self.toggle_button,
            self.delete_button,
        ):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout = QVBoxLayout(box)
        layout.addWidget(self.table, stretch=1)
        layout.addLayout(buttons)

        self.add_button.clicked.connect(self.add_category)
        self.edit_button.clicked.connect(self.edit_category)
        self.toggle_button.clicked.connect(self.toggle_category)
        self.delete_button.clicked.connect(self.delete_category)
        self.table.itemDoubleClicked.connect(lambda: self.edit_category())
        self.table.itemSelectionChanged.connect(self._update_buttons)
        return box

    # ---- 汇率 ----

    def save_rate(self) -> None:
        try:
            self._ledger.set_rate(self.rate.text())
        except ValidationError as error:
            show_error(self.rate_error, str(error))
            return
        self._show_rate("已保存，")

    def _show_rate(self, prefix: str = "") -> None:
        rate = self._ledger.current_rate()
        show_error(self.rate_error, "")
        self.rate.setText("" if rate is None else format(rate, "f"))
        self.rate_status.setText(
            "尚未设置，记录 CNY 账目前需要填写"
            if rate is None
            else f"{prefix}当前汇率：{format_rate(rate)}"
        )

    # ---- 分类 ----

    def refresh(self) -> None:
        self._show_rate()
        self._refresh_categories()

    def _refresh_categories(self, select_id: int | None = None) -> None:
        if select_id is None and (selected := self.selected()) is not None:
            select_id = selected.id
        self._categories = self._ledger.list_categories(include_disabled=True)
        self.table.clearSelection()
        self.table.setRowCount(len(self._categories))
        for row, category in enumerate(self._categories):
            texts = (
                category.name,
                KIND_NAMES[category.kind],
                "是" if category.is_fixed else "",
                "已停用" if category.is_disabled else "使用中",
            )
            for column, text in enumerate(texts):
                self.table.setItem(row, column, QTableWidgetItem(text))
            if category.id == select_id:
                self.table.selectRow(row)
        self._update_buttons()

    def selected(self) -> Category | None:
        rows = self.table.selectionModel().selectedRows()
        return self._categories[rows[0].row()] if rows else None

    def _update_buttons(self) -> None:
        category = self.selected()
        for button in (self.edit_button, self.toggle_button, self.delete_button):
            button.setEnabled(category is not None)
        is_disabled = category is not None and category.is_disabled
        self.toggle_button.setText("重新启用" if is_disabled else "停用")

    def add_category(self) -> None:
        self._run_dialog(CategoryDialog(self._ledger, parent=self))

    def edit_category(self) -> None:
        category = self.selected()
        if category is not None:
            self._run_dialog(CategoryDialog(self._ledger, category, self))

    def _run_dialog(self, dialog: CategoryDialog) -> None:
        dialog.exec()
        saved = dialog.saved
        dialog.deleteLater()
        if saved is not None:
            self._refresh_categories(saved.id)

    def toggle_category(self) -> None:
        category = self.selected()
        if category is not None:
            self._ledger.set_category_disabled(category.id, not category.is_disabled)
            self._refresh_categories()

    def delete_category(self) -> None:
        category = self.selected()
        if category is None:
            return
        if self._ledger.category_is_used(category.id):
            warn(
                self,
                f"分类“{category.name}”已有账目，不能删除",
                "可以改为停用：旧账目保留，新增账目时不再出现。",
            )
            return
        if not confirm(
            self,
            f"确定删除分类“{category.name}”吗？",
            "这个分类还没有账目。删除后无法恢复，为它设置过的分类预算也会一并删除。",
            "删除",
        ):
            return
        self._ledger.delete_category(category.id)
        self._refresh_categories()
