"""路径与常量。程序的所有写入都限制在项目目录内。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
BACKUP_DIR = ROOT / "backups"
EXPORT_DIR = ROOT / "exports"
CACHE_DIR = ROOT / ".cache"
DB_PATH = DATA_DIR / "finance.db"


def ensure_in_project(path: Path | str) -> Path:
    """返回解析后的绝对路径；路径（含符号链接指向）在项目外时拒绝。"""
    resolved = Path(path).resolve()
    if not resolved.is_relative_to(ROOT):
        raise ValueError(f"拒绝写入项目目录以外的位置：{resolved}")
    return resolved
