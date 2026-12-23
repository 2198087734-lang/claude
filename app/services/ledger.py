"""记账规则与校验：账目、分类、当前汇率。"""

import re
import sqlite3
from datetime import date
from decimal import Decimal

from app.db.connection import transaction
from app.models import (
    Category,
    Currency,
    Kind,
    LedgerView,
    Transaction,
    TransactionData,
    TransactionFilter,
    TransactionInput,
    ValidationError,
)
from app.money import parse_amount, parse_rate, to_pln
from app.repositories.categories import CategoryRepository
from app.repositories.settings import SettingsRepository
from app.repositories.transactions import TransactionRepository

_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def parse_date(text: str) -> str:
    """只接受真实存在的 YYYY-MM-DD 日期。"""
    cleaned = text.strip()
    if not cleaned:
        raise ValidationError("请选择日期")
    try:
        if _DATE.fullmatch(cleaned) is None:
            raise ValueError
        return date.fromisoformat(cleaned).isoformat()
    except ValueError:
        raise ValidationError("日期不正确，请使用 2026-01-31 这样的格式") from None


def parse_kind(value: str) -> Kind:
    try:
        return Kind(value)
    except ValueError:
        raise ValidationError("请选择收入或支出") from None


def _parse_currency(value: str) -> Currency:
    try:
        return Currency(value)
    except ValueError:
        raise ValidationError("币种只支持 PLN 和 CNY") from None


class LedgerService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._transactions = TransactionRepository(conn)
        self._categories = CategoryRepository(conn)
        self._settings = SettingsRepository(conn)

    # ---- 汇率 ----

    def current_rate(self) -> Decimal | None:
        return self._settings.get_rate()

    def set_rate(self, text: str) -> Decimal:
        """修改当前汇率，只影响之后新增的账目。"""
        rate = parse_rate(text)
        with transaction(self._conn):
            self._settings.set_rate(rate)
        return rate

    # ---- 账目 ----

    def add_transaction(self, entry: TransactionInput) -> Transaction:
        with transaction(self._conn):
            data = self._validate(entry, existing=None)
            return self.get_transaction(self._transactions.add(data))

    def update_transaction(
        self, transaction_id: int, entry: TransactionInput
    ) -> Transaction:
        """修改账目，沿用该笔当时的汇率。"""
        with transaction(self._conn):
            existing = self.get_transaction(transaction_id)
            data = self._validate(entry, existing=existing.data)
            self._transactions.update(transaction_id, data)
            return self.get_transaction(transaction_id)

    def delete_transaction(self, transaction_id: int) -> None:
        with transaction(self._conn):
            if not self._transactions.delete(transaction_id):
                raise ValidationError("这笔账目不存在，可能已被删除")

    def get_transaction(self, transaction_id: int) -> Transaction:
        found = self._transactions.get(transaction_id)
        if found is None:
            raise ValidationError("这笔账目不存在，可能已被删除")
        return found

    def list_transactions(self, start: str, end: str) -> list[Transaction]:
        return self.search(TransactionFilter(start=start, end=end)).transactions

    def search(self, criteria: TransactionFilter) -> LedgerView:
        """按条件筛选账目，并给出这批账目的 PLN 收支合计。"""
        start = None if criteria.start is None else parse_date(criteria.start)
        end = None if criteria.end is None else parse_date(criteria.end)
        if start is not None and end is not None and start > end:
            raise ValidationError("开始日期不能晚于结束日期")
        rows = self._transactions.search(
            TransactionFilter(
                start=start,
                end=end,
                kind=None if criteria.kind is None else parse_kind(criteria.kind).value,
                category_id=criteria.category_id,
                currency=None
                if criteria.currency is None
                else _parse_currency(criteria.currency).value,
                keyword=criteria.keyword.strip(),
            )
        )

        def total(kind: Kind) -> int:
            return sum(row.data.amount_pln for row in rows if row.data.kind is kind)

        return LedgerView(rows, total(Kind.INCOME), total(Kind.EXPENSE))

    def preview_transaction(
        self, entry: TransactionInput, transaction_id: int | None = None
    ) -> TransactionData:
        """按保存时的同一套规则校验和折算，但不写入数据库。"""
        existing = None
        if transaction_id is not None:
            existing = self.get_transaction(transaction_id).data
        return self._validate(entry, existing=existing)

    def _validate(
        self, entry: TransactionInput, existing: TransactionData | None
    ) -> TransactionData:
        occurred_on = parse_date(entry.occurred_on)
        kind = parse_kind(entry.kind)
        amount_minor = parse_amount(entry.amount)
        currency = _parse_currency(entry.currency)

        category = self._require_category(entry.category_id)
        if category.kind is not kind:
            raise ValidationError(f"分类“{category.name}”与所选的收支类型不符")
        keeps_category = existing is not None and existing.category_id == category.id
        if category.is_disabled and not keeps_category:
            raise ValidationError(f"分类“{category.name}”已停用，请选择其他分类")

        # 历史账目沿用自己的汇率；只有当时没有汇率、现在又改成 CNY 时才取当前汇率
        rate = existing.rate if existing is not None else self._settings.get_rate()
        if rate is None and currency is Currency.CNY:
            rate = self._settings.get_rate()
        return TransactionData(
            occurred_on=occurred_on,
            kind=kind,
            amount_minor=amount_minor,
            currency=currency,
            rate=rate,
            amount_pln=to_pln(amount_minor, currency, rate),
            category_id=category.id,
            note=entry.note.strip(),
        )

    # ---- 分类 ----

    def list_categories(self, *, include_disabled: bool = False) -> list[Category]:
        return self._categories.list_all(include_disabled=include_disabled)

    def add_category(self, name: str, kind: str, *, is_fixed: bool = False) -> Category:
        parsed_kind = parse_kind(kind)
        with transaction(self._conn):
            name = self._check_category(name, parsed_kind, is_fixed)
            return self._require_category(
                self._categories.add(name, parsed_kind, is_fixed)
            )

    def update_category(
        self, category_id: int, name: str, *, is_fixed: bool
    ) -> Category:
        """改名或修改“是否固定支出”。后者会改变该分类全部历史账目的归类。"""
        with transaction(self._conn):
            category = self._require_category(category_id)
            name = self._check_category(name, category.kind, is_fixed, category_id)
            self._categories.update(category_id, name, is_fixed)
            return self._require_category(category_id)

    def category_is_used(self, category_id: int) -> bool:
        return self._categories.is_used(category_id)

    def set_category_disabled(self, category_id: int, disabled: bool) -> None:
        with transaction(self._conn):
            self._require_category(category_id)
            self._categories.set_disabled(category_id, disabled)

    def delete_category(self, category_id: int) -> None:
        with transaction(self._conn):
            category = self._require_category(category_id)
            if self._categories.is_used(category_id):
                raise ValidationError(
                    f"分类“{category.name}”已有账目，只能停用，不能删除"
                )
            self._categories.delete(category_id)

    def _check_category(
        self, name: str, kind: Kind, is_fixed: bool, own_id: int | None = None
    ) -> str:
        """校验分类内容，返回去掉首尾空格的名称。"""
        name = name.strip()
        if not name:
            raise ValidationError("请输入分类名称")
        if is_fixed and kind is not Kind.EXPENSE:
            raise ValidationError("只有支出分类可以设为固定支出")
        same_name = self._categories.find(name, kind)
        if same_name is not None and same_name.id != own_id:
            raise ValidationError(f"分类“{name}”已存在")
        return name

    def _require_category(self, category_id: int) -> Category:
        category = self._categories.get(category_id)
        if category is None:
            raise ValidationError("请选择有效的分类")
        return category
