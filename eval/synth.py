"""Synthetic hospital statements with known answers, for testing Itemize where real bills are too few.

Protocol (fixed on 2026-12-22, before any parser code was written):

* Eight layouts. A-D are the dev layouts: the parser may be tuned on them as much as needed.
  E-H are held out: written here, before the parser, and scored once at the end.
  E, F and G use conventions that A-D do not (positive credits in two credit columns,
  revenue-code rows with units, trailing-minus credits and day-month-year dates);
  H is a dev-like table photographed badly (tilt, blur, heavy JPEG).
* Each statement gets at most one planted problem, or none:
    duplicate          a charge row printed twice (and counted twice in the totals)
    total_mismatch     a printed total that the rows above it do not add up to
    balance_math       a printed balance that charges minus credits does not give
    unapplied_payment  a payment "received but not applied" that the amount due ignores
    insurance_pending  part of the bill still waiting on insurance
    summary_only       no line items at all, only an account summary
    date_outside_stay  a charge dated after the discharge date the patient gave
  Clean statements also carry traps that must NOT raise a flag: an unapplied payment
  that is already subtracted, $0.00 rows, the same service on different days.
* dev: 15 statements per layout, seed 7.  test: 40 per layout, seed 2026.
* Every statement is written two ways: a PNG page (read with OCR, the photo path) and
  plain text with columns kept by spaces (the copy-paste / PDF text path).

Run:  python eval/synth.py --split dev      (writes cache/synth/dev/*.png, *.txt and truth.jsonl)
Fonts: Windows TrueType fonts (Arial, Segoe UI, Calibri, Times New Roman, Verdana, Tahoma);
pass --fonts DIR elsewhere.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import zlib
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DEV_LAYOUTS = ["A", "B", "C", "D"]
TEST_LAYOUTS = ["E", "F", "G", "H"]
PER_LAYOUT = {"dev": 15, "test": 40}
SEEDS = {"dev": 7, "test": 2026}
PROBLEMS = ["duplicate", "total_mismatch", "balance_math", "unapplied_payment", "insurance_pending", "summary_only", "date_outside_stay"]
FLAG_OF = {
    "duplicate": "possible_duplicate",
    "total_mismatch": "total_mismatch",
    "balance_math": "balance_math",
    "unapplied_payment": "unapplied_payment",
    "insurance_pending": "insurance_pending",
    "summary_only": "ask_itemized",
    "date_outside_stay": "date_outside_stay",
}

# description, low $, high $, revenue code. Plain-English department names, not code-set descriptors.
FACILITY = [
    ("EMERGENCY ROOM - GENERAL", 800, 4500, "0450"),
    ("LABORATORY - CHEMISTRY", 40, 600, "0301"),
    ("LABORATORY - HEMATOLOGY", 30, 300, "0305"),
    ("PHARMACY - GENERAL", 5, 400, "0250"),
    ("RADIOLOGY - DIAGNOSTIC", 150, 900, "0320"),
    ("CT SCAN - HEAD", 1200, 5000, "0351"),
    ("MRI - SPINE", 1500, 6000, "0610"),
    ("ULTRASOUND", 300, 1500, "0402"),
    ("EKG/ECG", 100, 400, "0730"),
    ("OPERATING ROOM SERVICES", 3000, 15000, "0360"),
    ("ANESTHESIA", 800, 3000, "0370"),
    ("RECOVERY ROOM", 600, 2500, "0710"),
    ("MEDICAL/SURGICAL SUPPLIES", 20, 900, "0270"),
    ("IV THERAPY", 100, 700, "0260"),
    ("RESPIRATORY THERAPY", 80, 500, "0410"),
    ("PHYSICAL THERAPY EVALUATION", 150, 400, "0424"),
    ("OBSERVATION ROOM", 500, 3000, "0762"),
    ("BLOOD ADMINISTRATION", 200, 1200, "0391"),
    ("CLINIC VISIT", 150, 500, "0510"),
]
ROOM = ("ROOM AND BOARD - SEMI-PRIVATE", 1500, 4000, "0120")
PROFESSIONAL = [
    ("OFFICE VISIT, ESTABLISHED, LEVEL 3", 120, 250),
    ("EMERGENCY DEPT VISIT, LEVEL 4", 400, 1200),
    ("CHEST X-RAY READING", 30, 120),
    ("PATHOLOGY REPORT", 80, 400),
    ("ANESTHESIA SERVICES", 600, 2500),
    ("SURGEON FEE", 1500, 9000),
    ("CARDIOLOGY CONSULT", 250, 700),
]
PAYERS = ["NORTHSTAR HEALTH PLAN", "MEDICARE", "LAKEVIEW INSURANCE", "SUMMIT PPO", "BLUE RIVER HMO"]
DEPTS = ["Emergency Medicine", "General Surgery", "Radiology", "Internal Medicine", "Orthopedics", "Cardiology", "Family Medicine"]
HOSPITALS = ["Riverbend Medical Center", "Cedar Hill Hospital", "Northgate Health", "St. Brigid Regional", "Harbor View Clinic"]


@dataclass
class Charge:
    date: date
    desc: str
    cents: int
    units: int = 1
    rev: str = ""


@dataclass
class Credit:
    date: date
    desc: str
    cents: int
    kind: str  # ins_pay | adj | pat_pay | pending


@dataclass
class Visit:
    start: date
    end: date
    title: str
    inpatient: bool
    charges: list[Charge] = field(default_factory=list)
    credits: list[Credit] = field(default_factory=list)
    printed_total: int | None = None  # set only when a problem changes what is printed
    printed_balance: int | None = None

    @property
    def total(self) -> int:
        return sum(c.cents for c in self.charges)

    @property
    def credit_total(self) -> int:
        return sum(c.cents for c in self.credits)

    @property
    def balance(self) -> int:
        return self.total - self.credit_total

    def shown_total(self) -> int:
        return self.total if self.printed_total is None else self.printed_total

    def shown_balance(self) -> int:
        return self.balance if self.printed_balance is None else self.printed_balance


@dataclass
class Statement:
    id: str
    layout: str
    problem: str | None
    hospital: str
    statement_date: date
    visits: list[Visit]
    unapplied: int = 0
    unapplied_subtracted: bool = True
    summary_only: bool = False
    stay: tuple[date, date] | None = None  # what the patient tells the tool

    @property
    def amount_due(self) -> int:
        due = sum(v.shown_balance() for v in self.visits)
        if self.unapplied and self.unapplied_subtracted:
            due -= self.unapplied
        return due


def money(rng: random.Random, lo: float, hi: float) -> int:
    cents = int(rng.uniform(lo, hi) * 100)
    return cents - cents % 100 if rng.random() < 0.35 else cents


def make_visit(rng: random.Random, start: date, inpatient: bool, professional: bool, payer: str, layout: str) -> Visit:
    if professional:
        title = f"Professional Services - Dr. {rng.choice(['Okafor', 'Lindqvist', 'Moreno', 'Chen', 'Haddad', 'Novak'])}, {rng.choice(DEPTS)}"
        picks = rng.sample(PROFESSIONAL, rng.randint(1, 3))
        v = Visit(start, start, title, False)
        for d, lo, hi in picks:
            v.charges.append(Charge(start, d, money(rng, lo, hi)))
    else:
        nights = rng.randint(2, 5) if inpatient else 0
        end = start + timedelta(days=nights)
        title = f"{'Inpatient' if inpatient else 'Outpatient'} Visit #{rng.randint(100000, 999999)} - {rng.choice(DEPTS)}"
        v = Visit(start, end, title, inpatient)
        pool = rng.sample(FACILITY, rng.randint(3, 8 if layout in "DF" else 6))
        if inpatient:
            per_night = money(rng, ROOM[1], ROOM[2])
            per_night -= per_night % 100
            v.charges.append(Charge(start, ROOM[0], per_night * nights, nights, ROOM[3]))
        for d, lo, hi, rev in pool:
            day = start + timedelta(days=rng.randint(0, nights)) if inpatient else start
            v.charges.append(Charge(day, d, money(rng, lo, hi), 1, rev))
        if rng.random() < 0.25:  # same service on another day: legitimate, must not be flagged
            base = rng.choice(v.charges)
            if inpatient and nights and base.desc != ROOM[0]:
                other = start + timedelta(days=(base.date - start).days + 1) if base.date < end else start
                v.charges.append(Charge(other, base.desc, base.cents, 1, base.rev))
    if rng.random() < 0.12:
        v.charges.append(Charge(v.start, "PHARMACY - NO CHARGE ITEM", 0, 1, "0250"))
    total = v.total
    pay_day = start + timedelta(days=rng.randint(20, 35))
    ins = int(total * rng.uniform(0.15, 0.55))
    you = min(total - ins, rng.choice([0, 2500, 5000, 10000, 15000, 25000, 40000]) + rng.randint(0, 9999))
    adj = total - ins - you
    v.credits.append(Credit(pay_day, f"{payer} PAYMENT", ins, "ins_pay"))
    if adj > 0:
        v.credits.append(Credit(pay_day, f"{payer} CONTRACTUAL ADJUSTMENT", adj, "adj"))
    if you > 3000 and rng.random() < 0.2:
        paid = rng.randint(1000, you // 2)
        v.credits.append(Credit(pay_day + timedelta(days=12), "PATIENT PAYMENT - THANK YOU", paid, "pat_pay"))
    return v


def make_statement(rng: random.Random, sid: str, layout: str, problem: str | None) -> Statement:
    payer = rng.choice(PAYERS)
    sdate = date(2026, rng.randint(1, 11), rng.randint(1, 28))
    n = rng.choice([1, 1, 2, 2, 3])
    visits = []
    for i in range(n):
        start = sdate - timedelta(days=rng.randint(45, 160))
        inpatient = layout == "F" or (i == 0 and rng.random() < 0.3) or problem == "date_outside_stay" and i == 0
        professional = i > 0 and rng.random() < 0.5
        visits.append(make_visit(rng, start, inpatient and not professional, professional, payer, layout))
    if layout == "F":  # revenue-code bills are one hospital stay
        visits = visits[:1]
    main = visits[0]
    if main.inpatient:  # a hospital stay is billed on its own; the patient knows its dates
        visits = [main]
    st = Statement(sid, layout, problem, rng.choice(HOSPITALS), sdate, visits)
    if main.inpatient:
        st.stay = (main.start, main.end)
    if problem is None and rng.random() < 0.25 and st.amount_due > 3000:  # unapplied payment that IS already taken off: not a problem
        st.unapplied = rng.randint(1000, min(20000, st.amount_due - 1000))
        st.unapplied_subtracted = True

    if problem == "duplicate":
        v = rng.choice([x for x in visits if x.charges])
        c = rng.choice([c for c in v.charges if c.cents > 0])
        v.charges.insert(v.charges.index(c) + 1, Charge(c.date, c.desc, c.cents, c.units, c.rev))  # and it is billed to the patient
    elif problem == "total_mismatch":
        v = rng.choice(visits)
        delta = rng.choice([1, -1]) * rng.choice([100, 1000, 5000, 10000, rng.randint(101, 49999)])
        v.printed_total = v.total + delta
    elif problem == "balance_math":
        v = rng.choice(visits)
        delta = rng.choice([100, 2500, 5000, 10000, rng.randint(101, 30000)])
        v.printed_balance = v.balance + delta
    elif problem == "unapplied_payment":
        st.unapplied = rng.randint(1000, 25000)
        st.unapplied_subtracted = False
    elif problem == "insurance_pending":
        v = visits[0]
        pend = rng.randint(1500, 60000)
        v.credits.append(Credit(v.credits[0].date, "INSURANCE PENDING", pend, "pending"))
        if v.balance < 0:
            v.credits[-1].cents += v.balance
    elif problem == "summary_only":
        st.summary_only = True
    elif problem == "date_outside_stay":
        v = visits[0]
        assert st.stay is not None
        late = st.stay[1] + timedelta(days=rng.randint(1, 25))
        d, lo, hi, rev = rng.choice(FACILITY)
        v.charges.append(Charge(late, d, money(rng, lo, hi), 1, rev))
        v.credits[-1].cents += v.charges[-1].cents  # keep the balance plausible
    for v in visits:  # no negative balances
        if v.balance < 0:
            v.credits[-1].cents += v.balance
    return st


# ----------------------------------------------------------------------------- formatting

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def fmt_date(d: date, style: str) -> str:
    if style == "mdy2":
        return d.strftime("%m/%d/%y")
    if style == "mdy4":
        return d.strftime("%m/%d/%Y")
    if style == "mon":
        return d.strftime("%b %d, %Y")
    if style == "iso":
        return d.isoformat()
    if style == "monthday":
        return f"{MONTHS[d.month - 1]} {d.day}"
    if style == "dmy":
        return d.strftime("%d-%b-%y").upper()
    if style == "mdy_short":
        return f"{d.month}/{d.day}/{d.strftime('%y')}"
    raise ValueError(style)


def fmt_money(cents: int, style: str, credit: bool = False) -> str:
    whole = f"{abs(cents) / 100:,.2f}"
    neg = credit or cents < 0
    if style == "dollar_neg":
        return f"-${whole}" if neg else f"${whole}"
    if style == "paren":
        return f"({whole})" if neg else whole
    if style == "plain_pos":
        return f"${whole}"
    if style == "cr":
        return f"{whole} CR" if neg else whole
    if style == "trail":
        return f"{whole}-" if neg else whole
    if style == "plain":
        return f"-{whole}" if neg else whole
    raise ValueError(style)


Row = list[tuple[int, str, bool]]  # (x in px, text, bold)


def wrap(text: str, width: int) -> list[str]:
    words, out, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return [*out, cur] if cur else out


def header_rows(st: Statement, due_label: str, money_style: str, date_style: str) -> list[Row]:
    rows: list[Row] = [
        [(60, st.hospital, True), (1100, "PATIENT STATEMENT", True)],
        [(60, f"PO Box {1000 + int(st.id[-3:]) % 9000}, Springfield, ST 00000", False)],
        [(60, "Patient: Jordan Sample", False), (1100, f"Statement Date: {fmt_date(st.statement_date, date_style)}", False)],
        [(60, f"Account Number: {zlib.crc32(st.id.encode()) % 10**9:09d}", False), (1100, f"{due_label}: {fmt_money(st.amount_due, money_style if money_style != 'cr' else 'plain')}", True)],
        [],
    ]
    return rows


def summary_rows(st: Statement, labels: dict[str, str], money_style: str) -> list[Row]:
    total = sum(v.shown_total() for v in st.visits)
    ins = sum(c.cents for v in st.visits for c in v.credits if c.kind == "ins_pay")
    adj = sum(c.cents for v in st.visits for c in v.credits if c.kind in ("adj", "pending"))
    pat = sum(c.cents for v in st.visits for c in v.credits if c.kind == "pat_pay")
    rows: list[Row] = [[(60, labels.get("title", "Account Summary"), True)]]
    rows.append([(60, labels.get("charges", "Total Charges"), False), (900, fmt_money(total, money_style), False)])
    rows.append([(60, labels.get("ins", "Insurance Payments"), False), (900, fmt_money(ins, money_style, credit=True), False)])
    rows.append([(60, labels.get("adj", "Adjustments"), False), (900, fmt_money(adj, money_style, credit=True), False)])
    if pat:
        rows.append([(60, labels.get("pat", "Your Payments"), False), (900, fmt_money(pat, money_style, credit=True), False)])
    rows.append([(60, labels.get("due", "Amount Due"), True), (900, fmt_money(st.amount_due, money_style), True)])
    rows.append([])
    return rows


def unapplied_row(st: Statement, x_label: int, x_amt: int, money_style: str, label: str) -> list[Row]:
    if not st.unapplied:
        return []
    return [[(x_label, label, True), (x_amt, fmt_money(st.unapplied, money_style, credit=True), True)]]


# ----------------------------------------------------------------------------- the eight layouts


def layout_A(st: Statement) -> list[Row]:  # dev: one credits column, negative dollars, visit totals
    ms, ds = "dollar_neg", "mdy2"
    rows = header_rows(st, "Amount Due", ms, ds)
    if st.summary_only:
        return rows + summary_rows(st, {}, ms)
    X = {"date": 60, "desc": 230, "chg": 1020, "cr": 1230, "bal": 1450}
    rows.append([(X["date"], "Date", True), (X["desc"], "Description", True), (X["chg"], "Charges", True), (X["cr"], "Pmts/Adjs", True), (X["bal"], "Patient Balance", True)])
    for v in st.visits:
        rows.append([(X["date"], v.title, True)])
        for c in v.charges:
            rows.append([(X["date"], fmt_date(c.date, ds), False), (X["desc"], c.desc, False), (X["chg"], fmt_money(c.cents, ms), False)])
        for c in v.credits:
            rows.append([(X["date"], fmt_date(c.date, ds), False), (X["desc"], c.desc, False), (X["cr"], fmt_money(c.cents, ms, credit=True), False)])
        rows.append([(X["desc"], "Visit Total", True), (X["chg"], fmt_money(v.shown_total(), ms), True), (X["cr"], fmt_money(v.credit_total, ms, credit=True), True), (X["bal"], fmt_money(v.shown_balance(), ms), True)])
        rows.append([])
    rows += unapplied_row(st, X["desc"], X["cr"], ms, "Payments received not yet applied")
    rows.append([(X["desc"], "Amount Due", True), (X["bal"], fmt_money(st.amount_due, ms), True)])
    return rows


def layout_B(st: Statement) -> list[Row]:  # dev: one amount column, parentheses for credits, totals at the end
    ms, ds = "paren", "mdy4"
    rows = header_rows(st, "Balance Due", ms, ds)
    if st.summary_only:
        return rows + summary_rows(st, {"due": "Balance Due"}, ms)
    X = {"date": 60, "desc": 260, "amt": 1300}
    rows.append([(X["date"], "Date", True), (X["desc"], "Description", True), (X["amt"], "Amount", True)])
    for v in st.visits:
        for c in v.charges:
            rows.append([(X["date"], fmt_date(c.date, ds), False), (X["desc"], c.desc, False), (X["amt"], fmt_money(c.cents, ms), False)])
    for v in st.visits:
        for c in v.credits:
            rows.append([(X["date"], fmt_date(c.date, ds), False), (X["desc"], c.desc, False), (X["amt"], fmt_money(c.cents, ms, credit=True), False)])
    rows.append([])
    total = sum(v.shown_total() for v in st.visits)
    pays = sum(c.cents for v in st.visits for c in v.credits if c.kind in ("ins_pay", "pat_pay"))
    adjs = sum(c.cents for v in st.visits for c in v.credits if c.kind in ("adj", "pending"))
    rows.append([(X["desc"], "Total Charges", True), (X["amt"], fmt_money(total, ms), True)])
    rows.append([(X["desc"], "Total Payments", True), (X["amt"], fmt_money(pays, ms, credit=True), True)])
    rows.append([(X["desc"], "Total Adjustments", True), (X["amt"], fmt_money(adjs, ms, credit=True), True)])
    rows += unapplied_row(st, X["desc"], X["amt"], ms, "Unapplied payment")
    rows.append([(X["desc"], "Balance Due", True), (X["amt"], fmt_money(st.amount_due, ms), True)])
    return rows


def layout_C(st: Statement) -> list[Row]:  # dev: quantity column and separate insurance / adjustment / you-owe columns
    ms, ds = "plain_pos", "mon"
    rows = header_rows(st, "Please Pay", "dollar_neg", ds)
    if st.summary_only:
        return rows + summary_rows(st, {"due": "Please Pay"}, "dollar_neg")
    X = {"date": 60, "desc": 290, "qty": 860, "chg": 960, "ins": 1140, "adj": 1320, "owe": 1500}
    rows.append([(X["date"], "Date of Service", True), (X["desc"], "Description", True), (X["qty"], "Qty", True), (X["chg"], "Charges", True), (X["ins"], "Insurance Paid", True), (X["adj"], "Adjustments", True), (X["owe"], "You Owe", True)])
    for v in st.visits:
        rows.append([(X["date"], v.title, True)])
        for c in v.charges:
            rows.append([(X["date"], fmt_date(c.date, ds), False), (X["desc"], c.desc, False), (X["qty"], str(c.units), False), (X["chg"], fmt_money(c.cents, ms), False)])
        for c in v.credits:
            col = "ins" if c.kind == "ins_pay" else "adj"
            rows.append([(X["date"], fmt_date(c.date, ds), False), (X["desc"], c.desc, False), (X[col], fmt_money(c.cents, ms), False)])
        ins = sum(c.cents for c in v.credits if c.kind == "ins_pay")
        rows.append([(X["desc"], "Subtotal", True), (X["chg"], fmt_money(v.shown_total(), ms), True), (X["ins"], fmt_money(ins, ms), True), (X["adj"], fmt_money(v.credit_total - ins, ms), True), (X["owe"], fmt_money(v.shown_balance(), ms), True)])
        rows.append([])
    rows += unapplied_row(st, X["desc"], X["adj"], ms, "Payment received - not yet applied")
    rows.append([(X["desc"], "Please Pay", True), (X["owe"], fmt_money(st.amount_due, ms), True)])
    return rows


def layout_D(st: Statement) -> list[Row]:  # dev: account summary first, revenue codes, 'CR' credits
    ms, ds = "cr", "iso"
    rows = header_rows(st, "Current Balance", ms, ds)
    prev = 0
    rows += summary_rows(st, {"title": "Account Summary", "charges": "New Charges", "ins": "Payments", "adj": "Adjustments", "due": "Current Balance"}, ms)
    if st.summary_only:
        return rows
    X = {"date": 60, "code": 260, "desc": 380, "amt": 1300}
    rows.append([(X["date"], "Date", True), (X["code"], "Code", True), (X["desc"], "Description", True), (X["amt"], "Amount", True)])
    for v in st.visits:
        rows.append([(X["date"], v.title, True)])
        for c in v.charges:
            rows.append([(X["date"], fmt_date(c.date, ds), False), (X["code"], c.rev or "", False), (X["desc"], c.desc, False), (X["amt"], fmt_money(c.cents, ms), False)])
        for c in v.credits:
            rows.append([(X["date"], fmt_date(c.date, ds), False), (X["desc"], c.desc, False), (X["amt"], fmt_money(c.cents, ms, credit=True), False)])
        rows.append([(X["desc"], "Account Total", True), (X["amt"], fmt_money(v.shown_total(), ms), True)])
        rows.append([(X["desc"], "Account Balance", True), (X["amt"], fmt_money(v.shown_balance(), ms), True)])
        rows.append([])
    rows += unapplied_row(st, X["desc"], X["amt"], ms, "Unapplied credit on account")
    rows.append([(X["desc"], "Current Balance", True), (X["amt"], fmt_money(st.amount_due + prev, ms), True)])
    return rows


def layout_E(st: Statement) -> list[Row]:  # held out: two credit columns with positive numbers, month-day dates under a dated visit heading
    ms, ds = "plain_pos", "monthday"
    rows = header_rows(st, "Current Patient Balance Due", ms, "mon")
    if st.summary_only:
        return rows + summary_rows(st, {"due": "Current Patient Balance Due"}, ms)
    X = {"date": 60, "desc": 280, "chg": 900, "ins": 1080, "pat": 1270, "bal": 1460}
    rows.append([(X["date"], "Date", True), (X["desc"], "Description", True), (X["chg"], "Charges", True), (X["ins"], "Insurance Pmts/Adjs", True), (X["pat"], "Patient Pmts/Adjs", True), (X["bal"], "Patient Balance", True)])
    for v in st.visits:
        rows.append([(X["date"], v.title, True)])
        rows.append([(X["date"], fmt_date(v.start, "mon").replace(" 0", " "), False)])
        for c in v.charges:
            rows.append([(X["date"] + 20, fmt_date(c.date, ds), False), (X["desc"], c.desc, False), (X["chg"], fmt_money(c.cents, ms), False)])
        for c in v.credits:
            col = "pat" if c.kind == "pat_pay" else "ins"
            rows.append([(X["date"] + 20, fmt_date(c.date, ds), False), (X["desc"], c.desc, False), (X[col], fmt_money(c.cents, ms), False)])
        rows.append([(X["desc"], "Total", True), (X["bal"], fmt_money(v.shown_balance(), ms), True)])
        if v.printed_total is not None or rnd_flag(st, v):
            rows[-1].insert(1, (X["chg"], fmt_money(v.shown_total(), ms), True))
        rows.append([])
    rows += unapplied_row(st, X["desc"], X["pat"], ms, "Payments received not yet posted")
    rows.append([(X["desc"] + 300, "Current Patient Balance Due:", True), (X["bal"], fmt_money(st.amount_due, ms), True)])
    return rows


def rnd_flag(st: Statement, v: Visit) -> bool:
    """Layout E prints a charges total on some visits only (deterministic per visit)."""
    return (len(v.charges) + int(st.id[-2:])) % 2 == 0


def layout_F(st: Statement) -> list[Row]:  # held out: revenue-code itemized hospital bill with units, credits listed after the charges
    ms, ds = "plain", "mdy4"
    v = st.visits[0]
    rows = header_rows(st, "Patient Responsibility", "plain", ds)
    rows.append([(60, f"Admission Date: {fmt_date(v.start, ds)}", False), (700, f"Discharge Date: {fmt_date(v.end, ds)}", False)])
    rows.append([])
    if st.summary_only:
        return rows + summary_rows(st, {"due": "Patient Responsibility", "charges": "Total Billed"}, ms)
    X = {"rev": 60, "date": 200, "desc": 400, "units": 1080, "amt": 1300}
    rows.append([(X["rev"], "Rev Code", True), (X["date"], "Service Date", True), (X["desc"], "Description", True), (X["units"], "Units", True), (X["amt"], "Total Charges", True)])
    for c in sorted(v.charges, key=lambda c: (c.rev or "9999", c.date)):
        rows.append([(X["rev"], c.rev or "0999", False), (X["date"], fmt_date(c.date, ds), False), (X["desc"], c.desc, False), (X["units"], str(c.units), False), (X["amt"], fmt_money(c.cents, ms), False)])
    rows.append([(X["desc"], "TOTAL CHARGES", True), (X["amt"], fmt_money(v.shown_total(), ms), True)])
    rows.append([])
    for c in v.credits:
        rows.append([(X["date"], fmt_date(c.date, ds), False), (X["desc"], c.desc, False), (X["amt"], fmt_money(c.cents, ms, credit=True), False)])
    rows += unapplied_row(st, X["desc"], X["amt"], ms, "Payment on file, not yet applied")
    rows.append([(X["desc"], "PATIENT RESPONSIBILITY", True), (X["amt"], fmt_money(st.amount_due, ms), True)])
    return rows


def layout_G(st: Statement) -> list[Row]:  # held out: no dollar signs, trailing-minus credits, DD-MON-YY dates, wrapped descriptions
    ms, ds = "trail", "dmy"
    rows = header_rows(st, "Total Amount Due", ms, ds)
    if st.summary_only:
        return rows + summary_rows(st, {"due": "Total Amount Due"}, ms)
    X = {"date": 60, "desc": 240, "chg": 980, "cr": 1180, "bal": 1400}
    rows.append([(X["date"], "Svc Date", True), (X["desc"], "Description", True), (X["chg"], "Charges", True), (X["cr"], "Credits", True), (X["bal"], "Balance", True)])
    for v in st.visits:
        rows.append([(X["date"], v.title.upper(), True)])
        for c in v.charges:
            parts = wrap(c.desc, 22)
            rows.append([(X["date"], fmt_date(c.date, ds), False), (X["desc"], parts[0], False), (X["chg"], fmt_money(c.cents, ms), False)])
            rows += [[(X["desc"] + 20, p, False)] for p in parts[1:]]
        for c in v.credits:
            rows.append([(X["date"], fmt_date(c.date, ds), False), (X["desc"], c.desc, False), (X["cr"], fmt_money(c.cents, ms, credit=True), False)])
        rows.append([(X["desc"], "VISIT TOTALS", True), (X["chg"], fmt_money(v.shown_total(), ms), True), (X["cr"], fmt_money(v.credit_total, ms, credit=True), True), (X["bal"], fmt_money(v.shown_balance(), ms), True)])
        rows.append([])
    rows += unapplied_row(st, X["desc"], X["cr"], ms, "UNAPPLIED PAYMENTS")
    rows.append([(X["desc"], "TOTAL AMOUNT DUE", True), (X["bal"], fmt_money(st.amount_due, ms), True)])
    return rows


def layout_H(st: Statement) -> list[Row]:  # held out: different column words, rendered as a poor photo
    ms, ds = "dollar_neg", "mdy_short"
    rows = header_rows(st, "Amount Due Now", ms, ds)
    if st.summary_only:
        return rows + summary_rows(st, {"due": "Amount Due Now"}, ms)
    X = {"date": 60, "desc": 220, "chg": 1000, "cr": 1210, "bal": 1430}
    rows.append([(X["date"], "Service Date", True), (X["desc"], "Service", True), (X["chg"], "Billed", True), (X["cr"], "Credits", True), (X["bal"], "Owed", True)])
    for v in st.visits:
        rows.append([(X["date"], v.title, True)])
        for c in v.charges:
            rows.append([(X["date"], fmt_date(c.date, ds), False), (X["desc"], c.desc.title(), False), (X["chg"], fmt_money(c.cents, ms), False)])
        for c in v.credits:
            rows.append([(X["date"], fmt_date(c.date, ds), False), (X["desc"], c.desc.title(), False), (X["cr"], fmt_money(c.cents, ms, credit=True), False)])
        rows.append([(X["desc"], "Subtotal", True), (X["chg"], fmt_money(v.shown_total(), ms), True), (X["cr"], fmt_money(v.credit_total, ms, credit=True), True), (X["bal"], fmt_money(v.shown_balance(), ms), True)])
        rows.append([])
    rows += unapplied_row(st, X["desc"], X["cr"], ms, "Payment received, not yet applied")
    rows.append([(X["desc"], "Amount Due Now", True), (X["bal"], fmt_money(st.amount_due, ms), True)])
    return rows


LAYOUTS = {"A": layout_A, "B": layout_B, "C": layout_C, "D": layout_D, "E": layout_E, "F": layout_F, "G": layout_G, "H": layout_H}
FONTS = {"A": "arial", "B": "segoeui", "C": "tahoma", "D": "verdana", "E": "calibri", "F": "times", "G": "cour", "H": "arial"}


def to_text(rows: list[Row]) -> str:
    out = []
    for row in rows:
        line = ""
        for x, text, _ in sorted(row):
            col = x // 11
            if len(line) >= col:
                line += "  "
            else:
                line = line.ljust(col)
            line += text
        out.append(line.rstrip())
    return "\n".join(out) + "\n"


def to_png(rows: list[Row], path: Path, font_dir: Path, family: str, photo: bool, rng: random.Random) -> None:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    size = 22
    reg = ImageFont.truetype(str(font_dir / f"{family}.ttf"), size)
    bold_name = {"arial": "arialbd", "segoeui": "segoeuib", "tahoma": "tahomabd", "verdana": "verdanab", "calibri": "calibrib", "times": "timesbd", "cour": "courbd"}[family]
    bold_path = font_dir / f"{bold_name}.ttf"
    bold = ImageFont.truetype(str(bold_path), size) if bold_path.exists() else reg
    line_h = 34
    height = 120 + line_h * len(rows)
    img = Image.new("L", (1700, max(height, 900)), 255)
    draw = ImageDraw.Draw(img)
    y = 60
    for row in rows:
        for x, text, b in row:
            draw.text((x, y), text, fill=20, font=bold if b else reg)
        y += line_h
    if photo:
        img = img.rotate(rng.uniform(-1.4, 1.4), resample=Image.Resampling.BICUBIC, expand=True, fillcolor=235)
        img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.6, 1.1)))
        w, h = img.size
        shade = Image.linear_gradient("L").resize((w, h)).point(lambda p: 255 - p // 6)
        img = Image.composite(img, shade, Image.new("L", (w, h), 200))
        img.convert("RGB").save(path.with_suffix(".jpg"), quality=45)
        return
    img.save(path, optimize=True)


def truth(st: Statement) -> dict:
    charges = [] if st.summary_only else [
        {"date": c.date.isoformat(), "desc": c.desc, "amount": round(c.cents / 100, 2)} for v in st.visits for c in v.charges
    ]
    return {
        "id": st.id,
        "layout": st.layout,
        "problem": st.problem,
        "flags": [FLAG_OF[st.problem]] if st.problem else [],
        "amount_due": round(st.amount_due / 100, 2),
        "charges": charges,
        "context": {"admitted": st.stay[0].isoformat(), "discharged": st.stay[1].isoformat()} if st.stay else {},
    }


def generate(split: str, out: Path, font_dir: Path, images: bool = True) -> list[dict]:
    rng = random.Random(SEEDS[split])
    layouts = DEV_LAYOUTS if split == "dev" else TEST_LAYOUTS
    out.mkdir(parents=True, exist_ok=True)
    records = []
    for lay in layouts:
        n = PER_LAYOUT[split]
        # about 40% clean, the rest spread evenly over the seven problems
        plan: list[str | None] = [None] * math.ceil(n * 0.4)
        while len(plan) < n:
            plan.append(PROBLEMS[(len(plan) - math.ceil(n * 0.4)) % len(PROBLEMS)])
        rng.shuffle(plan)
        for i, prob in enumerate(plan):
            sid = f"{split}-{lay}-{i:03d}"
            st = make_statement(rng, sid, lay, prob)
            rows = LAYOUTS[lay](st)
            (out / f"{sid}.txt").write_text(to_text(rows), encoding="utf-8")
            if images:
                to_png(rows, out / f"{sid}.png", font_dir, FONTS[lay], lay == "H", rng)
            rec = truth(st)
            rec["image"] = f"{sid}.jpg" if lay == "H" else f"{sid}.png"
            rec["text"] = f"{sid}.txt"
            records.append(rec)
    with (out / "truth.jsonl").open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    return records


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--fonts", default="C:/Windows/Fonts")
    ap.add_argument("--no-images", action="store_true")
    a = ap.parse_args()
    recs = generate(a.split, ROOT / "cache" / "synth" / a.split, Path(a.fonts), images=not a.no_images)
    print(f"{len(recs)} statements -> cache/synth/{a.split}")


if __name__ == "__main__":
    main()
