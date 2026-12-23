"""账目页：筛选、列表、合计，以及新增、编辑、删除入口。"""

from datetime import date, timedelta

from PySide6.QtCore import (
    QAbstractTableModel,
    QDate,
    QModelIndex,
    QSignalBlocker,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from app.models import (
    Currency,
    Kind,
    Transaction,
    TransactionFilter,
    ValidationError,
)
from app.money import format_money, format_rate
from app.services.ledger import LedgerService
from app.ui.common import (
    KIND_NAMES,
    category_label,
    confirm,
    error_label,
    fill_combo,
    show_error,
    warn,
)
from app.ui.transaction_dialog import TransactionDialog

THIS_MONTH, LAST_MONTH, THIS_YEAR, ALL_DATES, CUSTOM = (
    "本月",
    "上月",
    "今年",
    "全部日期",
    "自定义",
)
INCOME_COLOR = QColor("#1f9d63")
NO_PARENT = QModelIndex()


def preset_range(preset: str, today: date) -> tuple[date, date] | None:
    """快捷日期对应的首尾两天；“全部日期”返回 None。"""
    first = today.replace(day=1)
    match preset:
        case "本月":
            next_month = (first + timedelta(days=31)).replace(day=1)
            return first, next_month - timedelta(days=1)
        case "上月":
            last = first - timedelta(days=1)
            return last.replace(day=1), last
        case "今年":
            return today.replace(month=1, day=1), today.replace(month=12, day=31)
        case _:
            return None


class TransactionModel(QAbstractTableModel):
    HEADERS = ("日期", "类型", "分类", "金额", "折合 PLN", "记账时汇率", "备注")
    RIGHT_ALIGNED = (3, 4)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: list[Transaction] = []
        self._categories: dict[int, str] = {}

    def set_rows(self, rows: list[Transaction], categories: dict[int, str]) -> None:
        self.beginResetModel()
        self._rows, self._categories = rows, categories
        self.endResetModel()

    def transaction(self, row: int) -> Transaction:
        return self._rows[row]

    def row_of(self, transaction_id: int | None) -> int | None:
        return next(
            (i for i, row in enumerate(self._rows) if row.id == transaction_id), None
        )

    def rowCount(self, parent=NO_PARENT) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=NO_PARENT) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation is not Qt.Orientation.Horizontal:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return self._alignment(section)
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        data = self._rows[index.row()].data
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            match index.column():
                case 0:
                    return data.occurred_on
                case 1:
                    return KIND_NAMES[data.kind]
                case 2:
                    return self._categories.get(data.category_id, "")
                case 3:
                    return format_money(data.amount_minor, data.currency)
                case 4:
                    return format_money(data.amount_pln)
                case 5:
                    # PLN 账目不需要折算，不显示汇率
                    is_cny = data.currency is Currency.CNY
                    return format_rate(data.rate) if is_cny else ""
                case 6:
                    return data.note
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return self._alignment(index.column())
        if role == Qt.ItemDataRole.ForegroundRole and data.kind is Kind.INCOME:
            return INCOME_COLOR if index.column() in (1, 3, 4) else None
        return None

    def _alignment(self, column: int) -> Qt.AlignmentFlag:
        right = column in self.RIGHT_ALIGNED
        side = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft
        return side | Qt.AlignmentFlag.AlignVCenter


class TransactionsPage(QWidget):
    def __init__(self, ledger: LedgerService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ledger = ledger
        self._build_filters()
        self._build_table()

        title = QLabel("账目")
        title.setObjectName("title")
        self.add_button = QPushButton("新增账目")
        self.add_button.setShortcut(QKeySequence.StandardKey.New)
        self.add_button.setToolTip("快捷键：⌘N")
        self.edit_button = QPushButton("编辑")
        self.delete_button = QPushButton("删除")
        header = QHBoxLayout()
        header.addWidget(title)
        header.addStretch(1)
        for button in (self.add_button, self.edit_button, self.delete_button):
            header.addWidget(button)

        dates = QHBoxLayout()
        dates.addWidget(QLabel("日期"))
        for widget in (self.preset, self.start, QLabel("至"), self.end):
            dates.addWidget(widget)
        dates.addStretch(1)
        others = QHBoxLayout()
        others.addWidget(QLabel("筛选"))
        for widget in (self.kind, self.category, self.currency):
            others.addWidget(widget)
        others.addWidget(self.keyword, stretch=1)
        others.addWidget(self.reset_button)

        self.error = error_label()
        self.notice = QLabel()
        self.notice.setObjectName("hint")
        self.summary = QLabel()
        self.summary.setObjectName("summary")
        footer = QHBoxLayout()
        footer.addWidget(self.summary)
        footer.addStretch(1)
        footer.addWidget(self.notice)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addLayout(header)
        layout.addLayout(dates)
        layout.addLayout(others)
        layout.addWidget(self.error)
        layout.addWidget(self.table, stretch=1)
        layout.addLayout(footer)

        self.add_button.clicked.connect(self.add)
        self.edit_button.clicked.connect(self.edit)
        self.delete_button.clicked.connect(self.delete)
        self.table.doubleClicked.connect(self.edit)
        self.table.selectionModel().selectionChanged.connect(self._update_buttons)
        self.refresh()

    def _build_filters(self) -> None:
        self.preset = QComboBox()
        self.preset.addItems([THIS_MONTH, LAST_MONTH, THIS_YEAR, ALL_DATES, CUSTOM])
        self.start, self.end = QDateEdit(), QDateEdit()
        for editor in (self.start, self.end):
            editor.setDisplayFormat("yyyy-MM-dd")
            editor.setCalendarPopup(True)
        self.kind = QComboBox()
        fill_combo(
            self.kind,
            [("全部类型", None)] + [(name, k.value) for k, name in KIND_NAMES.items()],
            None,
        )
        self.category = QComboBox()
        self.currency = QComboBox()
        fill_combo(
            self.currency,
            [("全部币种", None)] + [(c.value, c.value) for c in Currency],
            None,
        )
        self.keyword = QLineEdit()
        self.keyword.setPlaceholderText("搜索备注")
        self.keyword.setClearButtonEnabled(True)
        self.reset_button = QPushButton("重置")

        # 连续打字时稍等片刻再查询
        self._typing = QTimer(self)
        self._typing.setSingleShot(True)
        self._typing.setInterval(150)
        self._typing.timeout.connect(self.refresh)
        self.keyword.textChanged.connect(lambda: self._typing.start())
        for combo in (self.preset, self.kind, self.category, self.currency):
            combo.currentIndexChanged.connect(lambda: self.refresh())
        for editor in (self.start, self.end):
            editor.dateChanged.connect(lambda: self.refresh())
        self.reset_button.clicked.connect(self.reset_filters)

    def _build_table(self) -> None:
        self.model = TransactionModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for column, width in enumerate((100, 56, 120, 130, 130, 150)):
            self.table.setColumnWidth(column, width)

    # ---- 显示 ----

    def current_filter(self) -> TransactionFilter:
        start = end = None
        if self.preset.currentText() != ALL_DATES:
            start = self.start.date().toString("yyyy-MM-dd")
            end = self.end.date().toString("yyyy-MM-dd")
        return TransactionFilter(
            start=start,
            end=end,
            kind=self.kind.currentData(),
            category_id=self.category.currentData(),
            currency=self.currency.currentData(),
            keyword=self.keyword.text(),
        )

    def refresh(self, select_id: int | None = None) -> None:
        """按当前条件重新查询；select_id 指定要选中的账目，默认保持原选中项。"""
        self._typing.stop()
        self.notice.clear()
        if select_id is None and (selected := self.selected()) is not None:
            select_id = selected.id
        self._sync_dates()
        categories = self._ledger.list_categories(include_disabled=True)
        self._fill_categories(categories)
        try:
            view = self._ledger.search(self.current_filter())
        except ValidationError as error:
            show_error(self.error, str(error))
            self.model.set_rows([], {})
            self.summary.clear()
        else:
            show_error(self.error, "")
            self.model.set_rows(
                view.transactions, {c.id: category_label(c) for c in categories}
            )
            self.summary.setText(
                f"共 {len(view.transactions)} 笔　"
                f"收入合计 {format_money(view.income_pln)}　"
                f"支出合计 {format_money(view.expense_pln)}"
            )
        row = self.model.row_of(select_id)
        if row is not None:
            self.table.selectRow(row)
            self.table.scrollTo(self.model.index(row, 0))
        self._update_buttons()

    def _sync_dates(self) -> None:
        preset = self.preset.currentText()
        for editor in (self.start, self.end):
            editor.setEnabled(preset == CUSTOM)
        dates = preset_range(preset, date.today())
        if dates is not None:
            for editor, value in zip((self.start, self.end), dates, strict=True):
                with QSignalBlocker(editor):
                    editor.setDate(QDate(value.year, value.month, value.day))

    def _fill_categories(self, categories) -> None:
        kind = self.kind.currentData()
        items = [("全部分类", None)] + [
            (f"{KIND_NAMES[c.kind]} · {category_label(c)}", c.id)
            for c in categories
            if kind is None or c.kind == kind
        ]
        fill_combo(self.category, items, self.category.currentData())

    def reset_filters(self) -> None:
        for combo in (self.preset, self.kind, self.category, self.currency):
            with QSignalBlocker(combo):
                combo.setCurrentIndex(0)
        with QSignalBlocker(self.keyword):
            self.keyword.clear()
        self.refresh()

    def selected(self) -> Transaction | None:
        rows = self.table.selectionModel().selectedRows()
        return self.model.transaction(rows[0].row()) if rows else None

    def _update_buttons(self) -> None:
        has_selection = self.selected() is not None
        self.edit_button.setEnabled(has_selection)
        self.delete_button.setEnabled(has_selection)

    # ---- 操作 ----

    def add(self) -> None:
        self._run_dialog(TransactionDialog(self._ledger, parent=self))

    def edit(self) -> None:
        selected = self.selected()
        if selected is not None:
            self._run_dialog(TransactionDialog(self._ledger, selected, self))

    def _run_dialog(self, dialog: TransactionDialog) -> None:
        dialog.exec()
        saved = dialog.saved
        dialog.deleteLater()
        if saved is None:
            return
        self.refresh(saved.id)
        if self.model.row_of(saved.id) is None:
            self.notice.setText("已保存，但这笔账目不在当前筛选范围内")
        else:
            self.notice.setText("已保存")

    def delete(self) -> None:
        selected = self.selected()
        if selected is None:
            return
        data = selected.data
        category = self.model.index(self.model.row_of(selected.id), 2).data()
        detail = (
            f"{data.occurred_on}　{KIND_NAMES[data.kind]}　{category}　"
            f"{format_money(data.amount_minor, data.currency)}"
        )
        if data.note:
            detail += f"\n备注：{data.note}"
        if not confirm(
            self, "确定删除这笔账目吗？", f"{detail}\n删除后无法恢复。", "删除"
        ):
            return
        try:
            self._ledger.delete_transaction(selected.id)
        except ValidationError as error:
            warn(self, str(error))
            self.refresh()
            return
        self.refresh()
        self.notice.setText("已删除")
