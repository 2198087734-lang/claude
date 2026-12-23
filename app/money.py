"""金额与汇率的解析、折算、舍入、格式化。全程不使用浮点数。"""

import re
from decimal import Decimal

from app.models import Currency, ValidationError

MAX_MINOR = 99_999_999_999  # 999 999 999.99，远低于 SQLite 整数上限

# 中文输入法常见的全角字符，以及各类不换行空格
_NORMALIZE = str.maketrans(
    "０１２３４５６７８９．，－−\u00a0\u202f\u3000", "0123456789.,--   "
)
_AMOUNT = re.compile(r"([0-9]+|[0-9]{1,3}(?: [0-9]{3})+)(?:[.,]([0-9]+))?")
_RATE = re.compile(r"([0-9]{1,6})(?:[.,]([0-9]{1,6}))?")


def _clean(text: str) -> str:
    return text.translate(_NORMALIZE).strip()


def parse_amount(text: str, *, allow_zero: bool = False) -> int:
    """把 `12,50`、`12.50`、`1 234,50` 解析为整数最小单位。"""
    cleaned = _clean(text)
    if not cleaned:
        raise ValidationError("请输入金额")
    if cleaned.startswith("-"):
        raise ValidationError("金额不能为负数")
    match = _AMOUNT.fullmatch(cleaned)
    if match is None:
        raise ValidationError("金额格式不正确，请输入类似 12.50 或 12,50 的数字")
    whole, fraction = match[1].replace(" ", ""), match[2] or ""
    if len(fraction) > 2:
        raise ValidationError("金额最多两位小数，且不要用逗号或句点分隔千位")
    if len(whole.lstrip("0")) > 9:
        raise ValidationError("金额过大")
    minor = int(whole.lstrip("0") or "0") * 100 + int(fraction.ljust(2, "0"))
    if minor == 0 and not allow_zero:
        raise ValidationError("金额必须大于 0")
    return minor


def parse_rate(text: str) -> Decimal:
    """解析汇率，含义固定为“1 PLN = x CNY”。"""
    cleaned = _clean(text)
    if not cleaned:
        raise ValidationError("请输入汇率")
    if cleaned.startswith("-"):
        raise ValidationError("汇率不能为负数")
    if _RATE.fullmatch(cleaned) is None:
        raise ValidationError("汇率格式不正确，请输入类似 1.90 的数字，最多六位小数")
    rate = Decimal(cleaned.replace(",", "."))
    if rate == 0:
        raise ValidationError("汇率必须大于 0")
    return rate


def to_pln(amount_minor: int, currency: Currency, rate: Decimal | None) -> int:
    """折合为 PLN 格罗希：PLN = CNY ÷ 汇率，四舍五入（ROUND_HALF_UP）。"""
    if currency is Currency.PLN:
        return amount_minor
    if rate is None or rate <= 0:
        raise ValidationError("请先设置汇率（1 PLN = x CNY）")
    # 用整数运算做精确的四舍五入，避免先截断再舍入产生的二次误差
    numerator, denominator = rate.as_integer_ratio()
    return (2 * amount_minor * denominator + numerator) // (2 * numerator)


def format_minor(minor: int) -> str:
    """1234 → `12.34`；不加千位分隔符，避免与小数逗号混淆。"""
    sign = "-" if minor < 0 else ""
    whole, fraction = divmod(abs(minor), 100)
    return f"{sign}{whole}.{fraction:02d}"


def format_money(minor: int, currency: Currency = Currency.PLN) -> str:
    return f"{format_minor(minor)} {currency}"


def format_rate(rate: Decimal) -> str:
    return f"1 PLN = {rate:f} CNY"
