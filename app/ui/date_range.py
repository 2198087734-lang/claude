"""日期范围选择：快捷选项加起止日期，账目页和统计页共用。"""

from datetime import date, timedelta

from PySide6.QtCore import QDate, QSignalBlocker, Signal
from PySide6.QtWidgets import QComboBox, QDateEdit, QHBoxLayout, QLabel, QWidget

THIS_MONTH, LAST_MONTH, THIS_YEAR, ALL_DATES, CUSTOM = (
    "本月",
    "上月",
    "今年",
    "全部日期",
    "自定义",
)


def preset_range(preset: str, today: date) -> tuple[date, date] | None:
    """快捷日期对应的首尾两天；“全部日期”和“自定义”返回 None。"""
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


class DateRangeBar(QWidget):
    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.preset = QComboBox()
        self.preset.addItems([THIS_MONTH, LAST_MONTH, THIS_YEAR, ALL_DATES, CUSTOM])
        self.start, self.end = QDateEdit(), QDateEdit()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("日期"))
        for widget in (self.preset, self.start, QLabel("至"), self.end):
            layout.addWidget(widget)
        layout.addStretch(1)
        for editor in (self.start, self.end):
            editor.setDisplayFormat("yyyy-MM-dd")
            editor.setCalendarPopup(True)
            editor.dateChanged.connect(lambda: self.changed.emit())
        self.preset.currentIndexChanged.connect(self._preset_changed)
        self.sync()

    def _preset_changed(self) -> None:
        self.sync()
        self.changed.emit()

    def sync(self) -> None:
        """让起止日期跟上快捷选项；程序跨天运行时“本月”也会更新。"""
        preset = self.preset.currentText()
        for editor in (self.start, self.end):
            editor.setEnabled(preset == CUSTOM)
        dates = preset_range(preset, date.today())
        if dates is not None:
            for editor, value in zip((self.start, self.end), dates, strict=True):
                with QSignalBlocker(editor):
                    editor.setDate(QDate(value.year, value.month, value.day))

    def reset(self) -> None:
        with QSignalBlocker(self.preset):
            self.preset.setCurrentIndex(0)
        self.sync()

    def dates(self) -> tuple[str | None, str | None]:
        if self.preset.currentText() == ALL_DATES:
            return None, None
        return (
            self.start.date().toString("yyyy-MM-dd"),
            self.end.date().toString("yyyy-MM-dd"),
        )
