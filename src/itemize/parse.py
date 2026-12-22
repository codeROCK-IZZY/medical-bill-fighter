"""Reading a statement: find the table header, give every dollar amount a column, group rows into visits.

The parser works on positioned tokens (see layout.py), so the same code reads OCR boxes, PDF words
and pasted text. It never guesses a number: every amount it reports was printed on the page.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta

from itemize.layout import Row, Token
from itemize.money import DateHit, find_dates, parse_money

# ----------------------------------------------------------------------------- vocabulary

HEADER_WORDS = re.compile(
    r"^(date|dates|svc|service|services|description|desc|charge|charges|billed|amount|amounts|payments?|pmts|adjustments?|adjs|"
    r"credits?|debits?|insurance|patient|balance|owe|owed|you|what|paid|qty|units?|rev|code|provider|line|no\.?|of|by|or|any|"
    r"to|and|new|last|statement|total|allowed|co|pay|deductible|coinsurance|remark|status|claim|pending|remaining|previous|"
    r"responsibility|your|month|other|descrip-?|tion|now|plan|insurer|the|for|ins|pmt|adj|pmts/adjs|charge\s*description|"
    r"payments/|adjustments|patient\s*name\s*/?|name|department/description|reference)$",
    re.I,
)
MONEY_HEADER = re.compile(r"charge|billed|amount|payment|pmts|pmt|adj|credit|debit|paid|balance|owe|pending|allowed", re.I)

DUE = [  # (pattern, weight): the label whose amount the patient is being asked to pay
    (re.compile(r"total amount due", re.I), 10),
    (re.compile(r"balance now due|amount due now|due now", re.I), 9),
    (re.compile(r"(?<!insurance )balance due|please pay|pay this amount|total due\b", re.I), 8),
    (re.compile(r"patient responsibility|amount you owe|you owe\b", re.I), 7),
    (re.compile(r"(?<!current )(?<!past )amount due", re.I), 6),
    (re.compile(r"minimum (amount|payment|balance) due", re.I), 5),
    (re.compile(r"current amount due|payment due", re.I), 3),
    (re.compile(r"new account balance|total patient balance|current (patient )?balance|balance remaining|account balance$", re.I), 2),
]
TOTAL = re.compile(
    r"^(grand\s+)?totals?\b|\bsub-?totals?\b|\bvisit\s+totals?\b|\baccount\s+(total|balance|subtotals?)\b|"
    r"\btotal\s+(activity|charges|payments|adjustments|credits|for all services|billed|outstanding balance|payment plan balance)\b|"
    r"\b(non-payment plan\)?|account) totals\b|^hospital balance\b",
    re.I,
)
GRAND = re.compile(r"grand total|total for all services|^totals?$|total activity|\) totals", re.I)
UNAPPLIED = re.compile(r"not yet (applied|posted)|unapplied|payment on file|received not yet", re.I)
PENDING = re.compile(r"insurance pending|\bpending\b", re.I)
CREDIT = re.compile(
    r"payment|pymt|\bpmt\b|\bpaid\b|adjust|allowance|discount|write.?off|\bcredit|refund|contractual|co-?payment|non covered|\bins pymt\b",
    re.I,
)
INFO = re.compile(r"^(coinsurance|co-?insurance|deductible|copay|co-?pay|patient share)\b\s*:?", re.I)
HEADING = re.compile(
    r"\b(visit|account|acct|services|svcs|hospital|professional|provider|physician|admission|reference|encounter|"
    r"department|outpatient|inpatient|clinic|payment plan)\b",
    re.I,
)
EOB = re.compile(r"explanation of benefits", re.I)
NOT_A_BILL = re.compile(r"not a bill", re.I)
ADMIT = re.compile(r"admi(ssion|t)(ted)?\s*(date)?", re.I)
DISCHARGE = re.compile(r"discharge(d)?\s*(date)?", re.I)
STATEMENT_DATE = re.compile(r"statement\s*date", re.I)
PROSE = re.compile(r"[.?!]\s+\w|\b(you|your|we|our|please)\b.*\b(the|to|of|for)\b", re.I)


def column_role(label: str) -> str:
    s = label.lower()
    if "pend" in s:
        return "pending"
    if "insurance" in s and "balance" in s:
        return "ignore"
    if "billed to insurance" in s or ("charges billed" in s and "insurance" in s):
        return "ignore"
    if "last statement" in s or "previous" in s or "prior" in s:
        return "ignore"
    if "allowed" in s:
        return "ignore"
    if re.search(r"co\s*-?\s*pay|deductible|coinsurance", s):
        return "share"
    if re.search(r"owe|balance|responsib|remaining|amount due", s):
        return "balance"
    if re.search(r"pmt|payment|adj|credit|paid|allow", s):
        return "credit"
    if re.search(r"charge|billed|debit", s):
        return "charge"
    if re.search(r"\bamount\b|\bamounts\b", s):
        return "amount"
    if re.search(r"\bqty\b|units?\b", s):
        return "qty"
    if re.search(r"\bdate\b", s):
        return "date"
    if re.search(r"\bcode\b|\brev\b", s):
        return "code"
    return "text"


@dataclass
class Column:
    label: str
    role: str
    x0: float
    x1: float

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Item:
    kind: str  # charge | credit
    cents: int
    desc: str
    date: date | None
    section: int
    column: str  # header label of the column, "" without a header
    page: int
    row: int
    units: int | None = None


@dataclass
class Section:
    index: int
    title: str = ""
    date: date | None = None
    items: list[Item] = field(default_factory=list)
    printed: dict[str, int] = field(default_factory=dict)  # column label -> total printed on its Total row
    printed_charges: int | None = None
    printed_credits: int | None = None
    printed_balance: int | None = None
    total_label: str = ""
    pending: int = 0
    closed: bool = False
    row_balances: list[int] = field(default_factory=list)

    @property
    def charges(self) -> list[Item]:
        return [i for i in self.items if i.kind == "charge"]

    @property
    def credits(self) -> list[Item]:
        return [i for i in self.items if i.kind == "credit"]


@dataclass
class Parsed:
    kind: str = "statement"  # statement | eob
    amount_due: int | None = None
    amount_due_label: str = ""
    sections: list[Section] = field(default_factory=list)
    grand: dict[str, int] = field(default_factory=dict)
    grand_charges: int | None = None
    grand_credits: int | None = None
    grand_balance: int | None = None
    unapplied: list[int] = field(default_factory=list)
    pending: int = 0
    previous_balance: int = 0
    summary: dict[str, int] = field(default_factory=dict)
    eob_you_owe: int | None = None
    statement_date: date | None = None
    admitted: date | None = None
    discharged: date | None = None
    has_header: bool = False
    rows: list[str] = field(default_factory=list)

    @property
    def charges(self) -> list[Item]:
        return [i for s in self.sections for i in s.charges]

    @property
    def credits(self) -> list[Item]:
        return [i for s in self.sections for i in s.credits]


# ----------------------------------------------------------------------------- header


def _is_header_token(t: Token) -> bool:
    words = re.split(r"[\s/]+", t.text.strip().lower())
    words = [w.strip(":#.()") for w in words if w.strip(":#.()")]
    return bool(words) and len(words) <= 5 and all(HEADER_WORDS.match(w) for w in words)


def _header_row(row: Row) -> bool:
    if any(parse_money(t.text) for t in row.tokens) or len(row.tokens) < 2:
        return False
    hits = [t for t in row.tokens if _is_header_token(t)]
    money = [t for t in hits if MONEY_HEADER.search(t.text)]
    return len(hits) >= max(2, int(0.7 * len(row.tokens))) and bool(money)


def _header_block(rows: list[Row], i: int) -> tuple[list[Column], int, int]:
    """The header row plus header-like rows stacked right above or below it, merged into columns."""
    h = rows[i].h
    lo = hi = i
    while lo - 1 >= 0 and rows[lo - 1].page == rows[i].page and rows[lo].y - rows[lo - 1].y < 1.6 * h and _stackable(rows[lo - 1]):
        lo -= 1
    while hi + 1 < len(rows) and rows[hi + 1].page == rows[i].page and rows[hi + 1].y - rows[hi].y < 1.6 * h and _stackable(rows[hi + 1]):
        hi += 1
    toks = sorted((t for r in rows[lo : hi + 1] for t in r.tokens), key=lambda t: t.x0)
    groups: list[list[Token]] = []
    for t in toks:
        for g in groups:
            gx0, gx1 = min(x.x0 for x in g), max(x.x1 for x in g)
            overlap = min(gx1, t.x1) - max(gx0, t.x0)
            if overlap > 0.3 * min(gx1 - gx0, t.x1 - t.x0):
                g.append(t)
                break
        else:
            groups.append([t])
    cols = []
    for g in groups:
        label = " ".join(x.text for x in sorted(g, key=lambda x: (x.yc, x.x0)))
        cols.append(Column(label, column_role(label), min(x.x0 for x in g), max(x.x1 for x in g)))
    return sorted(cols, key=lambda c: c.x0), lo, hi


def _labels_above(above: Row, row: Row) -> bool:
    """A line of due / pending labels with no amounts, directly above a line of only amounts."""
    if above.page != row.page or row.y - above.y > 3.5 * row.h or any(parse_money(t.text) for t in above.tokens):
        return False
    return bool(PENDING.search(above.text)) or any(_due_weight(t.text) for t in above.tokens)


def _stackable(row: Row) -> bool:
    if not row.tokens or any(parse_money(t.text) for t in row.tokens):
        return False
    return all(_is_header_token(t) for t in row.tokens) or _header_row(row)


# ----------------------------------------------------------------------------- helpers


def _resolve(hit: DateHit, ref: date | None, statement: date | None) -> date | None:
    if hit.value:
        return hit.value
    base = ref or statement
    if not base:
        return None
    try:
        d = date(base.year, hit.month, hit.day)
    except ValueError:
        return None
    if d < base - timedelta(days=200):
        d = date(base.year + 1, hit.month, hit.day)
    if statement and d > statement + timedelta(days=31):
        d = date(d.year - 1, hit.month, hit.day)
    return d


def _money_column(t: Token, cols: list[Column], h: float) -> Column | None:
    money_cols = [c for c in cols if c.role in ("charge", "credit", "balance", "amount", "pending", "ignore", "share")]
    if not money_cols:
        return None
    first = min(c.x0 for c in money_cols)
    if t.x1 < first - 4 * h:  # an amount inside the description text, not in a column
        return None
    return min(money_cols, key=lambda c: min(abs(t.xc - c.xc), abs(t.x1 - c.x1), abs(t.x0 - c.x0)))


def _due_weight(label: str) -> int:
    for rx, w in DUE:
        if rx.search(label):
            return w
    return 0


# ----------------------------------------------------------------------------- main


def parse(rows: list[Row]) -> Parsed:
    out = Parsed(rows=[r.text for r in rows])
    full = "\n".join(out.rows)
    if EOB.search(full) and NOT_A_BILL.search(full):
        out.kind = "eob"
    page_w = {p: max((t.x1 for r in rows if r.page == p for t in r.tokens), default=1.0) for p in {r.page for r in rows}}

    # dates printed in the page heading
    for r in rows:
        txt = r.text
        for rx, attr in ((STATEMENT_DATE, "statement_date"), (ADMIT, "admitted"), (DISCHARGE, "discharged")):
            hm = rx.search(txt)
            if hm and getattr(out, attr) is None:
                hits = [h for h in find_dates(txt[hm.end() :]) if h.value]
                if hits:
                    setattr(out, attr, hits[0].value)
    if out.admitted and out.discharged and out.discharged < out.admitted:
        out.admitted = out.discharged = None

    due: list[tuple[int, int, int, str]] = []  # weight, -order, cents, label
    cols: list[Column] = []
    skip_until = -1
    sec = Section(0)
    out.sections.append(sec)
    last_service: date | None = None
    last_any: date | None = None
    pending_desc = ""

    def new_section(title: str = "") -> Section:
        nonlocal sec, last_service
        if sec.items or sec.printed_balance is not None or sec.printed_charges is not None:
            sec = Section(len(out.sections), title)
            out.sections.append(sec)
            last_service = None
        elif title:
            sec.title = f"{sec.title} {title}".strip()
        return sec

    header_at = [i for i, r in enumerate(rows) if _header_row(r)]
    for i, r in enumerate(rows):
        if i <= skip_until:
            continue
        if _header_row(r):
            cols, _lo, hi = _header_block(rows, i)
            out.has_header = out.has_header or any(c.role in ("charge", "amount") for c in cols)
            skip_until = hi
            continue
        money = [(t, m) for t in r.tokens if (m := parse_money(t.text))]
        texts = [t for t in r.tokens if not parse_money(t.text)]
        label_parts = []
        row_date: date | None = None
        # where the table starts: a date there is the service date even if other text sits to its left
        date_cols = [c for c in cols if c.role == "date"]
        table_left = (date_cols[0].x0 if date_cols else min(c.x0 for c in cols)) - 2 * r.h if cols else None
        first_in_table = next((t for t in r.tokens if table_left is not None and t.x0 >= table_left), None)
        if date_cols and table_left is not None:
            # words left of the table's date column belong to something printed beside the table (a guide, a letter)
            kept = [c for c in cols if c.role != "text"]
            texts = [t for t in texts if t.x1 >= table_left or any(min(c.x1, t.x1) - max(c.x0, t.x0) > 0 for c in kept)]
        for t in texts:
            hits = find_dates(t.text, allow_yearless=True)
            leading = t is r.tokens[0] or t.x0 < 0.35 * page_w[r.page] or t is first_in_table
            if hits and hits[0].start == 0 and row_date is None and leading:
                row_date = _resolve(hits[0], last_any, out.statement_date)
                rest = t.text[hits[0].end :].strip(" -:")
                if rest:
                    label_parts.append(rest)
                continue
            label_parts.append(t.text)
        label = " ".join(label_parts).strip()
        lower = label.lower()

        # amount the patient is asked to pay
        for t in texts:
            w = _due_weight(t.text)
            if w and len(t.text.split()) <= 7:
                right = [(mt, m) for mt, m in money if mt.x0 >= t.x0]
                if right:
                    _, m = min(right, key=lambda p: p[0].x0)
                    due.append((w, -i, m.cents, t.text))
                else:  # value printed below the label
                    for r2 in rows[i + 1 : i + 3]:
                        if r2.page != r.page or r2.y - r.y > 3.5 * r.h:
                            break
                        below = [
                            (t2, m2)
                            for t2 in r2.tokens
                            if (m2 := parse_money(t2.text)) and t2.x1 > t.x0 - 2 * r.h and t2.x0 < t.x1 + 2 * r.h
                        ]
                        if below:
                            due.append((w, -i, below[0][1].cents, t.text))
                            break
        if not money:
            if row_date:
                last_any = row_date
            is_heading = bool(HEADING.search(label)) and r.tokens[0].x0 < 0.5 * page_w[r.page] and len(label.split()) <= 14
            if is_heading and not PROSE.search(label):
                new_section(label)
                if row_date:
                    sec.date = sec.date or row_date
                    last_service = row_date
            elif row_date and not sec.charges:
                sec.date = sec.date or row_date
                last_service = row_date
            elif row_date:
                last_service = row_date
            if label and not is_heading and len(label.split()) <= 6:
                pending_desc = label
            continue
        if len(label.split()) > 14 and PROSE.search(label):
            continue  # a sentence that mentions amounts, not a table row
        above = [x for x in rows[max(0, i - 3) : i] if len(x.text.strip()) > 3]  # skip stray callout numbers
        if not label and row_date is None and above and _labels_above(above[-1], r):
            continue  # the values of a summary box whose labels are printed on the line above

        # roles for each amount on the row
        roles: list[tuple[str, str, Token, int]] = []  # role, column label, token, signed cents
        for t, m in money:
            col = _money_column(t, cols, r.h) if cols else None
            if cols and col is None:
                continue
            roles.append((col.role if col else "", col.label if col else "", t, m.signed))

        due_w = max((_due_weight(t.text) for t in texts if len(t.text.split()) <= 7), default=0)
        is_due = due_w >= 5
        if UNAPPLIED.search(label):
            out.unapplied.append(abs(roles[-1][3]) if roles else abs(money[-1][1].signed))
            continue
        if row_date is None and TOTAL.search(label) and not is_due:
            _total_row(out, sec, label, roles)
            continue
        if (is_due or due_w) and row_date is None:
            if PENDING.search(label):
                out.pending += abs(money[-1][1].signed)
            continue
        if row_date is None and INFO.search(label):
            continue
        if row_date is None and not cols and re.search(r"previous balance|last statement balance|prior balance", lower):
            out.previous_balance += money[-1][1].signed
            continue
        if PENDING.search(label) or any(role == "pending" and v for role, _, _, v in roles):
            amt = (
                sum(abs(v) for role, _, _, v in roles if role in ("pending", "credit", "amount", "charge", ""))
                if PENDING.search(label)
                else 0
            )
            amt += sum(abs(v) for role, _, _, v in roles if role == "pending" and not PENDING.search(label))
            sec.pending += amt
            out.pending += amt
            continue
        if not cols and row_date is None and _summary_line(out, lower, money[-1][1].signed):
            continue

        if not cols and row_date is None and header_at and i < header_at[0]:
            continue  # the account summary and payment coupon above the table repeat its totals; they are not services
        if row_date:
            last_any = row_date
        credit_text = bool(CREDIT.search(label))
        date_for_item = row_date
        if not credit_text and row_date:
            last_service = row_date
        if date_for_item is None and not credit_text:
            date_for_item = last_service or sec.date or last_any
        desc = label or pending_desc
        pending_desc = ""
        unlabeled = [x for x in roles if x[0] in ("", "amount")]
        if unlabeled and not any(x[0] in ("charge", "credit") for x in roles):
            # no column information: sign and words decide
            if len(unlabeled) >= 3 and not credit_text:
                roles = [("charge", unlabeled[0][1], unlabeled[0][2], unlabeled[0][3])] + [
                    ("credit" if v < 0 else "balance", lab, t, v) for _, lab, t, v in unlabeled[1:]
                ]
            else:
                roles = [(("credit" if credit_text or v < 0 else "charge"), lab, t, v) for _, lab, t, v in unlabeled]
        if sec.closed and any(role == "charge" and v > 0 and not credit_text for role, _, _, v in roles):
            new_section()
        units = None
        for t in texts:
            if re.fullmatch(r"\d{1,3}", t.text.strip()) and cols:
                c = min(cols, key=lambda c: abs(c.xc - t.xc))
                if c.role == "qty":
                    units = int(t.text)
        for role, lab, _t, v in roles:
            if role == "charge":
                kind = "credit" if (v < 0 or credit_text) else "charge"
                if kind == "charge" and v == 0 and not desc:
                    continue
                sec.items.append(
                    Item(
                        kind, abs(v), desc, date_for_item if kind == "charge" else (row_date or last_any), sec.index, lab, r.page, i, units
                    )
                )
            elif role == "credit":
                if v == 0:
                    continue
                sec.items.append(Item("credit", abs(v), desc, row_date or last_any, sec.index, lab, r.page, i))
            elif role == "balance":
                sec.row_balances.append(v)

    # amount due: strongest label, then the most repeated amount
    if due:
        best = max(w for w, _, _, _ in due)
        top = [d for d in due if d[0] == best]
        counts: dict[int, int] = {}
        for _, _, amt, _ in top:
            counts[amt] = counts.get(amt, 0) + 1
        pick = max(top, key=lambda d: (counts[d[2]], d[1]))
        out.amount_due, out.amount_due_label = pick[2], pick[3]
    if out.kind == "eob":
        out.eob_you_owe = (
            out.grand_balance
            if out.grand_balance is not None
            else next((s.printed_balance for s in reversed(out.sections) if s.printed_balance is not None), None)
        )
    out.sections = [s for s in out.sections if s.items or s.printed_balance is not None or s.printed_charges is not None]
    return out


def _summary_line(out: Parsed, lower: str, v: int) -> bool:
    keys = {
        "total charges": "charges",
        "new charges": "charges",
        "insurance payments": "insurance",
        "insurance pay": "insurance",
        "adjustments": "adjustments",
        "your payments": "patient",
        "patient payments": "patient",
        "patient pay": "patient",
        "payments": "payments",
    }
    for k, name in keys.items():
        if k in lower:
            out.summary[name] = out.summary.get(name, 0) + abs(v)
            return True
    return False


def _total_row(out: Parsed, sec: Section, label: str, roles: list[tuple[str, str, Token, int]]) -> None:
    lower = label.lower()
    vals = [(role, lab, v) for role, lab, _, v in roles]
    if not vals:
        return
    # Without columns: the words and the arithmetic decide what each number is
    if all(role in ("", "amount") for role, _, _ in vals):
        if "charge" in lower or "billed" in lower:
            vals = [("charge", lab, v) for _, lab, v in vals[:1]]
        elif re.search(r"payment|adjust|credit", lower):
            vals = [("credit", lab, v) for _, lab, v in vals[:1]]
        elif len(vals) >= 3:
            vals = [("charge", vals[0][1], vals[0][2]), ("credit", vals[1][1], vals[1][2]), ("balance", vals[-1][1], vals[-1][2])]
        elif len(vals) == 2:
            vals = [("charge", vals[0][1], vals[0][2]), ("balance", vals[1][1], vals[1][2])]
        else:
            v = vals[0][2]
            charges = sum(i.cents for i in sec.charges)
            net = charges - sum(i.cents for i in sec.credits) - sec.pending
            if charges and abs(v - charges) <= 1:
                role = "charge"
            elif abs(v - net) <= 1 or "balance" in lower or "owe" in lower:
                role = "balance"
            else:
                role = "charge"
            vals = [(role, vals[0][1], v)]
    with_lines = [s for s in out.sections if s.items or s.closed]
    grand_target = GRAND.search(label) and (
        ((sec.closed or not sec.items) and len(with_lines) >= 1) or ("grand" in lower and len(with_lines) >= 2)
    )
    credits = sum(i.cents for i in sec.credits)
    if not grand_target and credits:
        # a negative number that equals the payments is the payments total, even where it lines up under the balance
        vals = [
            ("credit" if role == "balance" and v < 0 and abs(-v - credits) <= max(2, credits // 100) else role, lab, v)
            for role, lab, v in vals
        ]
    if re.search(r"\btotal (charges|payments|adjustments|credits)\b", lower) and len(out.sections) > 1 and sec.closed:
        grand_target = True
    is_charge_only = all(role in ("charge",) for role, _, _ in vals) and "charge" in lower
    for role, lab, v in vals:
        key = f"{role}:{lab}"
        if grand_target:
            if role == "charge":
                out.grand_charges = (out.grand_charges or 0) + abs(v)
                out.grand[key] = abs(v)
            elif role == "credit":
                out.grand_credits = (out.grand_credits or 0) + abs(v)
                out.grand[key] = abs(v)
            elif role == "balance":
                out.grand_balance = v
        else:
            if role == "charge":
                sec.printed_charges = abs(v)
                sec.printed[key] = abs(v)
            elif role == "credit":
                sec.printed_credits = (sec.printed_credits or 0) + abs(v) if re.search(r"total (payments|adjustments)", lower) else abs(v)
                sec.printed[key] = abs(v)
            elif role == "balance":
                sec.printed_balance = v
    if not grand_target:
        sec.total_label = label
        if not is_charge_only and not re.search(r"total (payments|adjustments|credits)", lower):
            sec.closed = True


def median_row_height(rows: list[Row]) -> float:
    return statistics.median(r.h for r in rows) if rows else 30.0
