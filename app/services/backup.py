"""界面使用的备份功能；具体读写在 app/db/backup.py。"""

import sqlite3
from pathlib import Path

from app.db import backup as store
from app.db.backup import Backup, BackupError, Reason

__all__ = ["Backup", "BackupError", "BackupService", "Reason"]


class BackupService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._path = store.database_path(conn)

    @property
    def folder(self) -> Path | None:
        return None if self._path is None else store.backup_folder(self._path)

    def list_backups(self) -> list[Backup]:
        return [] if self._path is None else store.list_backups(self._path)

    def backup_now(self) -> Backup:
        return store.create_backup(self._conn, Reason.MANUAL)

    def backup_daily(self) -> bool:
        return store.backup_daily(self._conn)

    def restore(self, backup: Backup) -> Backup:
        """返回恢复前自动保存的那份备份，可用来反悔。"""
        return store.restore(self._conn, backup.path)
