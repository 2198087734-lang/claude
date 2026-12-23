"""程序入口：.venv/bin/python main.py"""

import sqlite3
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
from PySide6.QtWidgets import QApplication

from app.config import DB_PATH, PROJECT_FOUND, RESOURCE_DIR
from app.db.backup import (
    BackupError,
    DamagedDatabaseError,
    backup_daily,
    is_missing,
    list_backups,
    open_database,
    restore_file,
)
from app.ui.common import ask, warn
from app.ui.restore_dialog import choose_backup


def create_app() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("个人财务管理")
    # 日历和右键菜单等 Qt 自带文字使用中文
    QLocale.setDefault(QLocale(QLocale.Language.Chinese, QLocale.Country.China))
    translator = QTranslator(app)
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load("qtbase_zh_CN", folder):
        app.installTranslator(translator)
    app.setStyleSheet((RESOURCE_DIR / "ui" / "style.qss").read_text("utf-8"))
    return app


def explain(error: BaseException) -> str:
    """把常见的数据库错误换成看得懂的中文。"""
    text = str(error)
    if isinstance(error, sqlite3.Error):
        for sign, meaning in (
            ("locked", "账目文件正被另一个程序占用，请关闭后重试。"),
            ("readonly", "账目文件是只读的，或在程序运行时被移动、删除了。"),
            ("full", "磁盘空间不足。"),
            ("unable to open", "没有权限打开账目文件，或所在文件夹不可用。"),
            ("disk I/O", "读写磁盘时出错。"),
            ("malformed", "账目文件已损坏。请退出并重新打开程序，按提示从备份恢复。"),
        ):
            if sign in text:
                return f"{meaning}（{text}）"
    return f"程序遇到意外错误：{text}"


def report_exception(kind, error, trace) -> None:
    """界面操作中的意外错误：告诉用户没有完成，而不是毫无反应。"""
    traceback.print_exception(kind, error, trace)
    if issubclass(kind, Exception):
        warn(None, "操作没有完成", explain(error))


def open_or_restore(db_path: Path) -> sqlite3.Connection | None:
    """打开账本；丢失或损坏时让用户选择恢复。返回 None 表示用户选择退出。"""
    while True:
        title = detail = ""
        choices = ["从备份恢复…"]
        if is_missing(db_path):
            if not list_backups(db_path):
                return open_database(db_path)  # 第一次使用
            title = "没有找到账目数据库"
            detail = "但备份文件夹里有以前的备份。"
            choices.append("新建空账本")
        else:
            try:
                return open_database(db_path)
            except DamagedDatabaseError as error:
                if not list_backups(db_path):
                    raise
                title = "账目数据库已损坏"
                detail = (
                    f"可以从备份恢复，损坏的文件会移到备份文件夹保留。\n（{error}）"
                )
        choice = ask(None, title, detail, choices, "退出程序")
        if choice is None:
            return None
        if choice == 1:
            return open_database(db_path)
        backup = choose_backup(list_backups(db_path))
        if backup is not None:
            try:
                restore_file(db_path, backup.path)
            except BackupError as error:
                warn(None, "恢复没有完成", str(error))


def main(db_path: Path = DB_PATH) -> int:
    app = create_app()
    if not PROJECT_FOUND:
        warn(
            None,
            "找不到项目文件夹",
            "账目和备份都保存在项目文件夹内。"
            "请把这个程序放回项目文件夹（例如其中的 dist 文件夹）后再打开。",
        )
        return 1
    # 绘图库会在导入时建立缓存目录，因此确认项目位置之后才导入
    from app.ui.main_window import MainWindow

    sys.excepthook = report_exception
    is_new = is_missing(db_path)
    try:
        conn = open_or_restore(db_path)
    except (
        sqlite3.Error,
        OSError,
        RuntimeError,
        ValueError,
        BackupError,
        DamagedDatabaseError,
    ) as error:
        warn(
            None,
            "无法打开账目数据库",
            f"{error}\n文件位置：{db_path}\n程序没有改动该文件。",
        )
        return 1
    if conn is None:
        return 0
    try:
        if not is_new:
            try:
                backup_daily(conn)
            except BackupError as error:
                warn(
                    None,
                    "今天的自动备份没有成功",
                    f"{error}\n可以继续记账，但请尽快解决，再到设置页点“立即备份”。",
                )
        window = MainWindow(conn)
        window.show()
        return app.exec()
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
