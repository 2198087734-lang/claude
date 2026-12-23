"""各页面共用的小部件函数。"""

from collections.abc import Iterable

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QComboBox, QLabel, QMessageBox, QWidget

from app.models import Category, Kind

KIND_NAMES = {Kind.EXPENSE: "支出", Kind.INCOME: "收入"}


def fill_combo(
    combo: QComboBox, items: Iterable[tuple[str, object]], selected: object, default=0
) -> None:
    """重新填充下拉框并尽量保持选中项；找不到时选第 default 项（-1 为不选）。"""
    with QSignalBlocker(combo):
        combo.clear()
        for text, value in items:
            combo.addItem(text, value)
        index = -1 if selected is None else combo.findData(selected)
        combo.setCurrentIndex(index if index >= 0 else default)


def category_label(category: Category) -> str:
    return f"{category.name}（已停用）" if category.is_disabled else category.name


def error_label() -> QLabel:
    label = QLabel()
    label.setObjectName("error")
    label.setWordWrap(True)
    label.hide()
    return label


def show_error(label: QLabel, message: str) -> None:
    label.setText(message)
    label.setVisible(bool(message))


def set_tone(label: QLabel, tone: str) -> None:
    """切换文字颜色：good、bad 或空（普通），颜色定义在 style.qss。"""
    label.setProperty("tone", tone)
    label.style().unpolish(label)
    label.style().polish(label)


def confirm(parent: QWidget, title: str, detail: str, action: str) -> bool:
    """确认框；默认按钮是“取消”，避免误按回车。"""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setText(title)
    box.setInformativeText(detail)
    accept = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() == accept


def ask(
    parent: QWidget | None, title: str, detail: str, actions: list[str], cancel: str
) -> int | None:
    """多选一；返回所选项的序号，选 cancel 或按 Esc 返回 None。"""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setText(title)
    box.setInformativeText(detail)
    buttons = [box.addButton(a, QMessageBox.ButtonRole.AcceptRole) for a in actions]
    leave = box.addButton(cancel, QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(buttons[0])
    box.setEscapeButton(leave)
    box.exec()
    clicked = box.clickedButton()
    return buttons.index(clicked) if clicked in buttons else None


def warn(parent: QWidget | None, title: str, detail: str = "") -> None:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setText(title)
    box.setInformativeText(detail)
    box.addButton("知道了", QMessageBox.ButtonRole.AcceptRole)
    box.exec()
