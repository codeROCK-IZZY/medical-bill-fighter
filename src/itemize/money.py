"""Reading dollar amounts and dates the way bills print them."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

# 1,234.56 with every credit convention seen on statements: -$x, $-x, (x), x-, x CR.
# Exactly two decimals: account numbers, dates and quantities never look like this.
_MONEY = re.compile(
    r"""^(?P<lpar>\()?\s*(?P<lneg>[-–])?\s*(?P<cur>[$S]\s?)?\s*(?P<lneg2>[-–])?\s*
        (?P<num>\d{1,3}(?:[,.]\d{3})+|\d+)[.,](?P<cents>\d{2})
        \s*(?P<rpar>\))?\s*(?P<tneg>-|CR|cr)?$""",
    re.X,
)


@dataclass(frozen=True)
class Money:
    cents: int  # always >= 0
    negative: bool  # printed with a minus sign, parentheses, trailing minus or CR
    dollar: bool  # printed with a $ sign

    @property
    def signed(self) -> int:
        return -self.cents if self.negative else self.cents


_SPACE_POINT = re.compile(r"^(\(?[-–]?\s?\$\s?[-–]?\d[\d,]*) (\d{2}\)?)$")  # OCR reads "$167.94" as "$167 94"


def parse_money(text: str) -> Money | None:
    t = _SPACE_POINT.sub(r"\1.\2", text.strip())
    t = t.replace(" ", "") if len(t) < 24 else t
    t = t.replace("$-", "-$").replace("O", "0") if any(ch.isdigit() for ch in t) else t
    m = _MONEY.match(t)
    if not m:
        return None
    cur = m.group("cur")
    whole = re.sub(r"[,.]", "", m.group("num"))
    if len(whole) > 9:
        return None
    cents = int(whole) * 100 + int(m.group("cents"))
    neg = bool(m.group("lneg") or m.group("lneg2") or m.group("tneg") or (m.group("lpar") and m.group("rpar")))
    return Money(cents, neg, bool(cur))


def fmt(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) / 100:,.2f}"


MONTHS = {
    m: i + 1
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ]
    )
    for m in names
}

_MDY = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})(?![\d/])")
_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_DMONY = re.compile(r"(?<!\d)(\d{1,2})-([A-Za-z]{3})-(\d{2}|\d{4})(?!\d)")
_MON_D_Y = re.compile(r"\b([A-Za-z]{3,9})\.?\s*(\d{1,2})(?:st|nd|rd|th)?(?:,\s*|\s+)(\d{4})\b")
_MON_D = re.compile(r"^\s*([A-Za-z]{3,9})\.?\s*(\d{1,2})(?!\d|,?\s*\d{4})")


@dataclass(frozen=True)
class DateHit:
    start: int
    end: int
    value: date | None  # None when the year is missing
    month: int
    day: int


def _year(y: str) -> int:
    n = int(y)
    return n + 2000 if n < 100 and len(y) == 2 else n


def _mk(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def find_dates(text: str, allow_yearless: bool = False) -> list[DateHit]:
    """Every date in a string, in order. Month-day without a year only at the very start (statement rows)."""
    hits: list[DateHit] = []
    for rx, order in ((_MDY, "mdy"), (_ISO, "ymd"), (_DMONY, "dmy"), (_MON_D_Y, "mon")):
        for m in rx.finditer(text):
            if order == "mdy":
                mo, d, y = int(m.group(1)), int(m.group(2)), _year(m.group(3))
            elif order == "ymd":
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            elif order == "dmy":
                mon = MONTHS.get(m.group(2).lower())
                if not mon:
                    continue
                d, mo, y = int(m.group(1)), mon, _year(m.group(3))
            else:
                mon = MONTHS.get(m.group(1).lower())
                if not mon:
                    continue
                mo, d, y = mon, int(m.group(2)), int(m.group(3))
            v = _mk(y, mo, d)
            if v and 1990 <= v.year <= 2100 and not any(h.start <= m.start() < h.end for h in hits):
                hits.append(DateHit(m.start(), m.end(), v, mo, d))
    if allow_yearless and not hits:
        ym = _MON_D.match(text)
        if ym and (mon := MONTHS.get(ym.group(1).lower())) and 1 <= int(ym.group(2)) <= 31:
            hits.append(DateHit(ym.start(1), ym.end(2), None, mon, int(ym.group(2))))
    return sorted(hits, key=lambda h: h.start)
