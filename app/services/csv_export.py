"""把筛选出的账目导出为 CSV，供 Excel 等软件打开。"""

import csv
import io
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path

from app.config import EXPORT_DIR, ensure_in_project
from app.models import Currency, Kind, TransactionFilter, ValidationError
from app.money import format_minor
from app.services.ledger import LedgerService

HEADERS = (
    "日期",
    "类型",
    "分类",
    "金额",
    "币种",
    "折合 PLN",
    "记账时汇率（1 PLN = x CNY）",
    "备注",
)
_KIND_NAMES = {Kind.INCOME: "收入", Kind.EXPENSE: "支出"}
# 以这些字符开头的文字会被 Excel 当作公式；全角形式在部分语言版本中同样有效
_FORMULA_START = ("=", "+", "-", "@", "＝", "＋", "－", "＠", "\t", "\r", "\n")


class Separator(StrEnum):
    """分隔符与小数点成对使用，否则 Excel 会把金额认成文字或日期。"""

    COMMA = ","  # 小数用句点：中文、英文系统
    SEMICOLON = ";"  # 小数用逗号：波兰语等系统


@dataclass(frozen=True, slots=True)
class ExportResult:
    path: Path
    count: int
    income_pln: int
    expense_pln: int


def safe_text(text: str) -> str:
    """防止文字被当作公式执行：开头加一个单引号。"""
    return f"'{text}" if text.lstrip(" ").startswith(_FORMULA_START) else text


class CsvExportService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._ledger = LedgerService(conn)

    def export(self, criteria: TransactionFilter, separator: Separator) -> ExportResult:
        """导出符合条件的全部账目到 exports/，不覆盖已有文件。"""
        view = self._ledger.search(criteria)
        if not view.transactions:
            raise ValidationError("当前筛选范围内没有账目，无需导出")
        names = {
            c.id: c.name for c in self._ledger.list_categories(include_disabled=True)
        }

        def number(text: str) -> str:
            return text.replace(".", ",") if separator is Separator.SEMICOLON else text

        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, delimiter=separator.value, lineterminator="\r\n")
        writer.writerow(HEADERS)
        for row in view.transactions:
            data = row.data
            rate = format(data.rate, "f") if data.currency is Currency.CNY else ""
            writer.writerow(
                (
                    data.occurred_on,
                    _KIND_NAMES[data.kind],
                    safe_text(names[data.category_id]),
                    number(format_minor(data.amount_minor)),
                    data.currency.value,
                    number(format_minor(data.amount_pln)),
                    number(rate),
                    safe_text(data.note),
                )
            )
        path = self._write(criteria, buffer.getvalue())
        return ExportResult(
            path, len(view.transactions), view.income_pln, view.expense_pln
        )

    @staticmethod
    def _write(criteria: TransactionFilter, content: str) -> Path:
        folder = ensure_in_project(EXPORT_DIR)
        folder.mkdir(parents=True, exist_ok=True)
        period = "全部日期"
        if criteria.start or criteria.end:
            period = f"{criteria.start or '最早'}至{criteria.end or '最新'}"
        stem = f"账目_{period}_{datetime.now():%Y%m%d-%H%M%S}"
        number = 1
        while True:
            suffix = "" if number == 1 else f"-{number}"
            path = folder / f"{stem}{suffix}.csv"
            try:
                # x：文件已存在时报错而不是覆盖；utf-8-sig：带 BOM，Excel 才能认出中文
                with path.open("x", encoding="utf-8-sig", newline="") as file:
                    file.write(content)
                return path
            except FileExistsError:
                number += 1
