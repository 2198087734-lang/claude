import random
from decimal import ROUND_HALF_UP, Decimal, localcontext

import pytest

from app.models import Currency, ValidationError
from app.money import (
    format_minor,
    format_money,
    format_rate,
    parse_amount,
    parse_rate,
    to_pln,
)


@pytest.mark.parametrize(
    ("text", "minor"),
    [
        ("12,50", 1250),
        ("12.50", 1250),
        ("12.5", 1250),
        ("12", 1200),
        ("0.01", 1),
        ("007", 700),
        (" 12,50 ", 1250),
        ("1 234,50", 123450),
        ("1\u00a0234\u00a0567,89", 123456789),
        ("１２．５０", 1250),
        ("１２，５０", 1250),
        ("999999999.99", 99_999_999_999),
    ],
)
def test_parse_amount(text, minor):
    assert parse_amount(text) == minor


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "请输入金额"),
        ("   ", "请输入金额"),
        ("-5", "负数"),
        ("－5", "负数"),
        ("−5", "负数"),
        ("0", "大于 0"),
        ("0,00", "大于 0"),
        ("1,234", "两位小数"),
        ("1,234.50", "格式"),
        ("12.345", "两位小数"),
        ("12 34", "格式"),
        ("12.", "格式"),
        (".5", "格式"),
        ("+5", "格式"),
        ("1e3", "格式"),
        ("abc", "格式"),
        ("5²", "格式"),
        ("٣", "格式"),
        ("NaN", "格式"),
        ("Infinity", "格式"),
        ("1000000000", "过大"),
        ("9" * 5000, "过大"),
    ],
)
def test_parse_amount_rejects(text, message):
    with pytest.raises(ValidationError, match=message):
        parse_amount(text)


def test_zero_only_when_allowed():
    assert parse_amount("0", allow_zero=True) == 0
    with pytest.raises(ValidationError):
        parse_amount("-1", allow_zero=True)


@pytest.mark.parametrize("text", ["1.90", "1,90", "１．９０"])
def test_parse_rate(text):
    rate = parse_rate(text)
    assert rate == Decimal("1.90")
    assert format_rate(rate) == "1 PLN = 1.90 CNY"


@pytest.mark.parametrize(
    "text", ["", "0", "0.000000", "-1.9", "abc", "1e2", "1.2345678", "NaN"]
)
def test_parse_rate_rejects(text):
    with pytest.raises(ValidationError, match="汇率"):
        parse_rate(text)


@pytest.mark.parametrize(
    ("cny", "rate", "pln"),
    [
        (10000, "1.90", 5263),  # 验收标准 3：52.6315… → 52.63
        (1, "2", 1),  # 0.005 → 0.01，正好一半要进位
        (5, "2", 3),  # 0.025 → 0.03（银行家舍入会得到 0.02）
        (1, "2.000001", 0),  # 略小于一半，舍去
        (1, "1.999999", 1),  # 略大于一半，进位
        (10000, "0.5", 20000),
    ],
)
def test_to_pln_rounds_half_up(cny, rate, pln):
    assert to_pln(cny, Currency.CNY, Decimal(rate)) == pln


def test_to_pln_matches_decimal_reference():
    """与 Decimal 高精度算法逐一对照。"""
    rng = random.Random(20261223)
    with localcontext() as context:
        context.prec = 80
        for _ in range(20_000):
            amount = rng.randint(1, 10 ** rng.randint(1, 11) - 1)
            rate = Decimal(rng.randint(1, 10 ** rng.randint(1, 8))).scaleb(
                -rng.randint(0, 6)
            )
            expected = int((amount / rate).quantize(Decimal(1), ROUND_HALF_UP))
            assert to_pln(amount, Currency.CNY, rate) == expected, (amount, rate)


def test_pln_is_not_converted_and_cny_needs_rate():
    assert to_pln(1234, Currency.PLN, None) == 1234
    with pytest.raises(ValidationError, match="请先设置汇率"):
        to_pln(1234, Currency.CNY, None)


@pytest.mark.parametrize(
    ("minor", "text"),
    [(0, "0.00"), (5, "0.05"), (1250, "12.50"), (-5, "-0.05"), (-1250, "-12.50")],
)
def test_format_minor(minor, text):
    assert format_minor(minor) == text


def test_format_money():
    assert format_money(100) == "1.00 PLN"
    assert format_money(1250, Currency.CNY) == "12.50 CNY"
