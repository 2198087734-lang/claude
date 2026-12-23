"""路径与常量。程序的所有写入都限制在项目目录内。"""

import sys
from pathlib import Path


def find_project(start: Path) -> Path | None:
    """从 start 逐级向上找到含有 main.py 和 app/config.py 的项目目录。"""
    for folder in (start, *start.parents):
        if (folder / "main.py").is_file() and (folder / "app/config.py").is_file():
            return folder
    return None


RESOURCE_DIR = Path(__file__).resolve().parent  # 样式表等随程序分发的文件
_SOURCE_ROOT = RESOURCE_DIR.parent
if getattr(sys, "frozen", False):
    # 打包成 .app 后，代码在程序包里，数据仍放在程序包所在的项目目录
    _project = find_project(Path(sys.executable).resolve().parent)
else:
    _project = _SOURCE_ROOT
PROJECT_FOUND = _project is not None
ROOT = _project or _SOURCE_ROOT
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
