"""导出 CSV 的弹窗：选择格式，导出后告诉用户文件在哪里。"""

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.models import TransactionFilter, ValidationError
from app.money import format_money
from app.services.csv_export import CsvExportService, ExportResult, Separator
from app.ui.common import error_label, show_error


class ExportDialog(QDialog):
    def __init__(
        self,
        exporter: CsvExportService,
        criteria: TransactionFilter,
        count: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._exporter, self._criteria = exporter, criteria
        self.result_info: ExportResult | None = None
        self.setWindowTitle("导出 CSV")
        self.setMinimumWidth(440)
        self.separator = QComboBox()
        self.separator.addItem("逗号分隔，小数 12.50（中文、英文系统）", ",")
        self.separator.addItem("分号分隔，小数 12,50（波兰语系统）", ";")
        hint = QLabel("如果 Excel 打开后所有内容挤在一列，请换另一种格式重新导出。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.error = error_label()
        form = QFormLayout()
        form.addRow("内容", QLabel(f"当前筛选结果，共 {count} 笔"))
        form.addRow("格式", self.separator)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setAutoDefault(False)
        self.save_button = QPushButton("导出")
        self.save_button.setDefault(True)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addWidget(self.error)
        layout.addLayout(buttons)
        self.save_button.clicked.connect(self._export)
        self.cancel_button.clicked.connect(self.reject)

    def _export(self) -> None:
        try:
            self.result_info = self._exporter.export(
                self._criteria, Separator(self.separator.currentData())
            )
        except ValidationError as error:
            show_error(self.error, str(error))
            return
        except OSError as error:
            show_error(self.error, f"文件没有写入成功：{error}")
            return
        self.accept()


def show_result(parent: QWidget, result: ExportResult) -> None:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Information)
    box.setText(f"已导出 {result.count} 笔账目")
    box.setInformativeText(
        f"收入合计 {format_money(result.income_pln)}\n"
        f"支出合计 {format_money(result.expense_pln)}\n\n{result.path}"
    )
    done = box.addButton("完成", QMessageBox.ButtonRole.AcceptRole)
    folder = box.addButton("打开文件夹", QMessageBox.ButtonRole.ActionRole)
    box.setDefaultButton(done)
    box.setEscapeButton(done)
    box.exec()
    if box.clickedButton() == folder:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(result.path.parent)))
