"""程序入口：.venv/bin/python main.py"""

import sqlite3
import sys
import traceback

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
from PySide6.QtWidgets import QApplication

from app.config import DB_PATH, ROOT
from app.db.connection import connect
from app.db.schema import initialize
from app.ui.common import warn
from app.ui.main_window import MainWindow


def create_app() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("个人财务管理")
    # 日历和右键菜单等 Qt 自带文字使用中文
    QLocale.setDefault(QLocale(QLocale.Language.Chinese, QLocale.Country.China))
    translator = QTranslator(app)
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load("qtbase_zh_CN", folder):
        app.installTranslator(translator)
    app.setStyleSheet((ROOT / "app" / "ui" / "style.qss").read_text("utf-8"))
    return app


def report_exception(kind, error, trace) -> None:
    """界面操作中的意外错误：告诉用户没有完成，而不是毫无反应。"""
    traceback.print_exception(kind, error, trace)
    if issubclass(kind, Exception):
        warn(None, "操作没有完成", f"程序遇到意外错误：{error}")


def main(db_path=DB_PATH) -> int:
    app = create_app()
    sys.excepthook = report_exception
    try:
        conn = connect(db_path)
        initialize(conn)
    except (sqlite3.Error, OSError, RuntimeError, ValueError) as error:
        warn(
            None,
            "无法打开账目数据库",
            f"{error}\n文件位置：{db_path}\n程序没有改动该文件。",
        )
        return 1
    window = MainWindow(conn)
    window.show()
    try:
        return app.exec()
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
