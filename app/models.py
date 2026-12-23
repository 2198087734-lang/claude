"""账目、分类、预算的数据结构。金额一律是整数最小单位（分 / 格罗希）。"""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class ValidationError(ValueError):
    """用户输入不符合规则；异常文字是可以直接显示的中文提示。"""


class Kind(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"


class Currency(StrEnum):
    PLN = "PLN"
    CNY = "CNY"


@dataclass(frozen=True, slots=True)
class Category:
    id: int
    name: str
    kind: Kind
    is_fixed: bool
    is_disabled: bool


@dataclass(frozen=True, slots=True)
class TransactionInput:
    """用户填写的原始内容，尚未校验。"""

    occurred_on: str
    kind: str
    amount: str
    currency: str
    category_id: int
    note: str = ""


@dataclass(frozen=True, slots=True)
class TransactionData:
    """校验并折算后、可以入库的账目内容。"""

    occurred_on: str
    kind: Kind
    amount_minor: int
    currency: Currency
    rate: Decimal | None  # 记账时汇率：1 PLN = rate CNY；PLN 账目在未设置汇率时为 None
    amount_pln: int
    category_id: int
    note: str


@dataclass(frozen=True, slots=True)
class Transaction:
    id: int
    data: TransactionData
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class TransactionFilter:
    """账目筛选条件；None 或空文字表示不限。日期范围含首尾两天。"""

    start: str | None = None
    end: str | None = None
    kind: str | None = None
    category_id: int | None = None
    currency: str | None = None
    keyword: str = ""  # 在备注中查找，不区分大小写


@dataclass(frozen=True, slots=True)
class LedgerView:
    """一次筛选的结果；合计由同一批账目得出，与列表必然一致。"""

    transactions: list[Transaction]
    income_pln: int
    expense_pln: int


@dataclass(frozen=True, slots=True)
class Budget:
    month: str  # YYYY-MM
    total: int
    fixed_reserve: int
