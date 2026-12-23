"""测试公共部分。全部使用虚构数据；临时文件写在项目内的 .cache/pytest_tmp。"""

import os

# 界面测试不弹出真实窗口；必须在创建 QApplication 之前设置
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from app.config import CACHE_DIR
from app.db.connection import connect
from app.db.schema import initialize
from app.models import TransactionInput
from app.services.budget import BudgetService
from app.services.ledger import LedgerService


def pytest_configure(config):
    CACHE_DIR.mkdir(exist_ok=True)  # --basetemp 要求上级目录已存在


@pytest.fixture
def conn():
    connection = connect(":memory:")
    initialize(connection)
    yield connection
    connection.close()


@pytest.fixture
def ledger(conn):
    return LedgerService(conn)


@pytest.fixture
def budgets(conn):
    return BudgetService(conn)


@pytest.fixture
def category_id(ledger):
    """按名称取分类 id。"""
    return lambda name: next(
        c.id for c in ledger.list_categories(include_disabled=True) if c.name == name
    )


@pytest.fixture
def entry(category_id):
    """生成一笔默认有效的账目，可逐项覆盖。"""

    def make(category="餐饮", **overrides):
        values = {
            "occurred_on": "2026-04-10",
            "kind": "expense",
            "amount": "12.50",
            "currency": "PLN",
            "category_id": category_id(category),
            "note": "",
        }
        return TransactionInput(**(values | overrides))

    return make
