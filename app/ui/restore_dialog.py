"""选择一份备份用于恢复；设置页和启动时的恢复共用。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.services.backup import Backup, Reason

REASON_NAMES = {
    Reason.DAILY: "每日自动",
    Reason.MANUAL: "手动",
    Reason.UPGRADE: "升级前",
    Reason.RESTORE: "恢复前",
    Reason.OTHER: "其他文件",
}


class RestoreDialog(QDialog):
    HEADERS = ("备份时间", "类型", "账目")

    def __init__(self, backups: list[Backup], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._backups = backups
        self.chosen: Backup | None = None
        self.setWindowTitle("从备份恢复")
        self.resize(480, 380)
        self.table = QTableWidget(len(backups), len(self.HEADERS))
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
        for row, backup in enumerate(backups):
            texts = (
                f"{backup.created_at:%Y-%m-%d %H:%M:%S}",
                REASON_NAMES[backup.reason],
                "无法读取" if backup.count is None else f"{backup.count} 笔",
            )
            for column, text in enumerate(texts):
                self.table.setItem(row, column, QTableWidgetItem(text))

        self.cancel_button = QPushButton("取消")
        self.cancel_button.setAutoDefault(False)
        self.restore_button = QPushButton("恢复所选备份")
        self.restore_button.setAutoDefault(False)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.restore_button)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("选择要恢复到哪个时间点："))
        layout.addWidget(self.table, stretch=1)
        layout.addLayout(buttons)

        self.cancel_button.clicked.connect(self.reject)
        self.restore_button.clicked.connect(self._choose)
        self.table.itemSelectionChanged.connect(self._update_button)
        for row, backup in enumerate(backups):
            if backup.count is not None:  # 默认选中最近一份可读的
                self.table.selectRow(row)
                break
        self._update_button()

    def _selected(self) -> Backup | None:
        rows = self.table.selectionModel().selectedRows()
        return self._backups[rows[0].row()] if rows else None

    def _update_button(self) -> None:
        backup = self._selected()
        self.restore_button.setEnabled(backup is not None and backup.count is not None)

    def _choose(self) -> None:
        self.chosen = self._selected()
        self.accept()


def choose_backup(
    backups: list[Backup], parent: QWidget | None = None
) -> Backup | None:
    dialog = RestoreDialog(backups, parent)
    dialog.exec()
    chosen = dialog.chosen
    dialog.deleteLater()
    return chosen
