from datetime import date

import pytest

from itemize.money import find_dates, parse_money


@pytest.mark.parametrize(
    ("text", "cents", "neg"),
    [
        ("$1,234.56", 123456, False),
        ("-$80.00", 8000, True),
        ("$-80.00", 8000, True),
        ("(5.00)", 500, True),
        ("($640.00)", 64000, True),
        ("125.00-", 12500, True),
        ("125.00 CR", 12500, True),
        ("0.00", 0, False),
        ("$ 25.00", 2500, False),
    ],
)
def test_money_formats(text: str, cents: int, neg: bool) -> None:
    m = parse_money(text)
    assert m is not None and m.cents == cents and m.negative == neg


@pytest.mark.parametrize("text", ["12/26/17", "100000315", "1-800-985-3059", "20.5", "Page 2", "4.00%", "0120"])
def test_not_money(text: str) -> None:
    assert parse_money(text) is None


def test_dates() -> None:
    assert find_dates("05/08/26 ULTRASOUND")[0].value == date(2026, 5, 8)
    assert find_dates("Jan 05, 2026")[0].value == date(2026, 1, 5)
    assert find_dates("15-JAN-26")[0].value == date(2026, 1, 15)
    assert find_dates("2026-03-01")[0].value == date(2026, 3, 1)
    assert find_dates("December 28, 2015")[0].value == date(2015, 12, 28)
    h = find_dates("December 28 BLUE CRO PAYMENT", allow_yearless=True)[0]
    assert h.value is None and (h.month, h.day) == (12, 28)
    assert find_dates("13/45/2020") == []


def test_ocr_space_for_decimal_point() -> None:
    m = parse_money("-$167 94")
    assert m is not None and m.signed == -16794
    assert parse_money("12 34") is None  # no dollar sign: a quantity or a code, not money
