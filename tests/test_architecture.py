"""检查 CLAUDE.md 第 1、4 节的硬性约束：分层方向、无联网、SQL 位置。"""

import ast
import re

import pytest

from app.config import ROOT

FILES = [*sorted((ROOT / "app").rglob("*.py")), ROOT / "main.py"]
NETWORK = {
    "socket",
    "ssl",
    "http",
    "urllib",
    "ftplib",
    "smtplib",
    "requests",
    "httpx",
    "aiohttp",
}
SQL = re.compile(
    r"\b(SELECT|INSERT INTO|UPDATE \w+\s+SET|DELETE FROM|CREATE (TABLE|INDEX))\b"
)
# 每一层不允许导入的内容
FORBIDDEN = {
    "repositories": ("app.services", "app.ui", "PySide6"),
    "services": ("app.ui", "PySide6", "matplotlib"),
    "db": ("app.repositories", "app.services", "app.ui", "PySide6"),
    "ui": ("app.repositories", "app.db"),
}


def imports(path):
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield node.module or ""


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_layering_and_no_network(path):
    names = list(imports(path))
    assert not {name.split(".")[0] for name in names} & NETWORK
    assert not any(
        name.startswith(("PySide6.QtNetwork", "PySide6.QtWeb")) for name in names
    )
    layer = path.relative_to(ROOT).parts[1:2]
    layer = layer[0] if layer else "main"
    assert not [name for name in names if name.startswith(FORBIDDEN.get(layer, ()))]
    if layer not in ("repositories", "db"):
        assert SQL.search(path.read_text("utf-8")) is None
    assert "QSettings" not in path.read_text("utf-8")
