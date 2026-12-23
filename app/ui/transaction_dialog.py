"""新增 / 编辑账目的弹窗。"""

from datetime import date

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.models import Currency, Kind, Transaction, TransactionInput, ValidationError
from app.money import format_minor, format_money, format_rate
from app.services.ledger import LedgerService
from app.ui.common import (
    KIND_NAMES,
    category_label,
    error_label,
    fill_combo,
    show_error,
)


class TransactionDialog(QDialog):
    """保存成功后关闭，结果在 saved；校验不通过时留在原处并显示原因。"""

    def __init__(
        self,
        ledger: LedgerService,
        existing: Transaction | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._ledger = ledger
        self._existing = existing
        self.saved: Transaction | None = None
        self.setWindowTitle("新增账目" if existing is None else "编辑账目")
        self.setMinimumWidth(440)

        self.kind = QComboBox()
        for kind, name in KIND_NAMES.items():
            self.kind.addItem(name, kind.value)
        self.date = QDateEdit(QDate.currentDate())
        self.date.setDisplayFormat("yyyy-MM-dd")
        self.date.setCalendarPopup(True)
        self.amount = QLineEdit()
        self.amount.setPlaceholderText("例如 12.50 或 12,50")
        self.currency = QComboBox()
        for currency in Currency:
            self.currency.addItem(currency.value, currency.value)
        self.category = QComboBox()
        self.category.setPlaceholderText("请选择分类")
        self.note = QLineEdit()
        self.note.setPlaceholderText("可不填")
        self.hint = QLabel()
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        self.error = error_label()

        amount_row = QHBoxLayout()
        amount_row.addWidget(self.amount, stretch=1)
        amount_row.addWidget(self.currency)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.addRow("类型", self.kind)
        form.addRow("日期", self.date)
        form.addRow("金额", amount_row)
        form.addRow("分类", self.category)
        form.addRow("备注", self.note)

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
        layout.addWidget(self.hint)
        layout.addWidget(self.error)
        layout.addLayout(buttons)

        if existing is not None:
            data = existing.data
            self.kind.setCurrentIndex(self.kind.findData(data.kind.value))
            self.date.setDate(QDate.fromString(data.occurred_on, "yyyy-MM-dd"))
            self.amount.setText(format_minor(data.amount_minor))
            self.currency.setCurrentIndex(self.currency.findData(data.currency.value))
            self.note.setText(data.note)
        self._fill_categories()
        self._update_hint()

        self.kind.currentIndexChanged.connect(self._fill_categories)
        for signal in (
            self.kind.currentIndexChanged,
            self.category.currentIndexChanged,
            self.currency.currentIndexChanged,
            self.date.dateChanged,
            self.amount.textChanged,
        ):
            signal.connect(self._update_hint)
        self.save_button.clicked.connect(self._save)
        self.cancel_button.clicked.connect(self.reject)
        self.amount.setFocus()

    def _fill_categories(self) -> None:
        own_id = None if self._existing is None else self._existing.data.category_id
        items = [
            (category_label(c), c.id)
            for c in self._ledger.list_categories(include_disabled=True)
            if c.kind == self.kind.currentData()
            # 停用的分类不再提供选择，除非这笔账目原本就在用
            and (not c.is_disabled or c.id == own_id)
        ]
        # 新增时不预选分类，避免忘记选择而记错
        fill_combo(self.category, items, own_id, default=-1)

    def _entry(self) -> TransactionInput:
        return TransactionInput(
            occurred_on=self.date.date().toString("yyyy-MM-dd"),
            kind=self.kind.currentData(),
            amount=self.amount.text(),
            currency=self.currency.currentData(),
            category_id=self.category.currentData(),
            note=self.note.text(),
        )

    def _update_hint(self) -> None:
        lines = []
        if self.currency.currentData() == Currency.CNY:
            lines.append(self._conversion_hint())
        if self.date.date().toPython() > date.today():
            lines.append(self._future_hint())
        self.hint.setText("\n".join(filter(None, lines)))
        self.hint.setVisible(bool(self.hint.text()))

    def _conversion_hint(self) -> str:
        rate = None if self._existing is None else self._existing.data.rate
        source = "当前汇率" if rate is None else "记账时汇率"
        rate = rate or self._ledger.current_rate()
        if rate is None:
            return "尚未设置汇率，请先到“设置”页填写，再记录 CNY 账目"
        text = f"按{source} {format_rate(rate)} 折算"
        try:
            data = self._ledger.preview_transaction(
                self._entry(), self._existing and self._existing.id
            )
        except ValidationError:
            return text  # 还没填完，保存时再提示具体问题
        return f"{text}，折合 {format_money(data.amount_pln)}"

    def _future_hint(self) -> str:
        if self.kind.currentData() == Kind.INCOME:
            return "日期在今天之后，请确认没有选错"
        return "日期在今天之后，请确认没有选错。日常支出到当天才计入每日额度，固定支出按整月计算"

    def _save(self) -> None:
        self.date.interpretText()
        try:
            if self._existing is None:
                self.saved = self._ledger.add_transaction(self._entry())
            else:
                self.saved = self._ledger.update_transaction(
                    self._existing.id, self._entry()
                )
        except ValidationError as error:
            show_error(self.error, str(error))
            return
        self.accept()
