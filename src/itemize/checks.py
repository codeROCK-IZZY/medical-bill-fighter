"""The checks a patient advocate runs on a bill, done with the numbers the parser read off the page."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher

from itemize.money import fmt
from itemize.parse import Item, Parsed, Section

TOL = 1  # cents


@dataclass
class Finding:
    code: str
    severity: str  # problem: likely error in your favor | check: ask about it | info: good to know
    title: str
    detail: str
    cents: int = 0  # money at stake, when known
    evidence: list[str] = field(default_factory=list)
    rows: list[int] = field(default_factory=list)  # printed rows the finding is about


@dataclass
class Context:
    """What the patient tells us that the bill cannot."""

    admitted: date | None = None
    discharged: date | None = None
    eob_you_owe: int | None = None  # cents, from the insurer's Explanation of Benefits


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _same_desc(a: str, b: str) -> bool:
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return na == nb
    return na == nb or SequenceMatcher(None, na, nb).ratio() >= 0.85


def _ev(i: Item) -> str:
    d = i.date.strftime("%m/%d/%Y") if i.date else "no date"
    return f"{d}  {i.desc or '(no description)'}  {fmt(i.cents)}"


def run(p: Parsed, ctx: Context | None = None) -> list[Finding]:
    ctx = ctx or Context()
    out: list[Finding] = []
    if p.kind == "eob":
        owe = f" It says you owe {fmt(p.eob_you_owe)}." if p.eob_you_owe is not None else ""
        out.append(
            Finding(
                "eob",
                "check",
                "This is an Explanation of Benefits, not a bill",
                "Your insurer sends this to show what it paid." + owe + " Don't pay from it. Keep it and compare it with the bill "
                "from the hospital or doctor: the bill should not ask for more than the EOB says you owe.",
                p.eob_you_owe or 0,
            )
        )
        return out

    charges = p.charges
    if not charges and (p.amount_due or 0) > 0:
        out.append(
            Finding(
                "ask_itemized",
                "check",
                "Ask for an itemized bill",
                "This is a summary: it shows totals but not each service, so nobody can check it line by line. Ask the billing office "
                "for an itemized bill with every date, service, code and price. People on Medicare have a federal right to one "
                "within 30 days of asking; most hospitals give one to anyone who asks.",
            )
        )

    out += _duplicates(charges)
    out += _totals(p)
    out += _balances(p)
    out += _unapplied(p)
    if p.pending > 0:
        out.append(
            Finding(
                "insurance_pending",
                "check",
                f"{fmt(p.pending)} is still with your insurance",
                "Part of this bill is still being processed by your insurer. Wait for the Explanation of Benefits before paying that part: "
                "what you owe can change.",
                p.pending,
            )
        )
    out += _stay(p, ctx, charges)
    out += _room_nights(p, ctx, charges)
    if ctx.eob_you_owe is not None and p.amount_due is not None and p.amount_due > ctx.eob_you_owe + TOL:
        gap = p.amount_due - ctx.eob_you_owe
        out.append(
            Finding(
                "eob_mismatch",
                "problem",
                f"The bill asks for {fmt(gap)} more than your insurer says you owe",
                f"Your Explanation of Benefits says you owe {fmt(ctx.eob_you_owe)}; this bill asks for {fmt(p.amount_due)}. "
                "If the provider is in your network, it generally cannot bill you more than the EOB amount. Ask the billing office "
                "to correct the bill, and call your insurer if they won't.",
                gap,
            )
        )
    return out


def _duplicates(charges: list[Item]) -> list[Finding]:
    out = []
    seen: list[Item] = []
    flagged: set[int] = set()
    for c in charges:
        if c.cents == 0 or c.date is None:
            seen.append(c)
            continue
        for s in seen:
            if s.date == c.date and s.cents == c.cents and _same_desc(s.desc, c.desc) and id(s) not in flagged:
                flagged.add(id(s))
                flagged.add(id(c))
                out.append(
                    Finding(
                        "possible_duplicate",
                        "check",
                        f"Listed twice: {c.desc or 'a charge'} on {c.date.strftime('%m/%d/%Y')}",
                        "The same service, date and price appear twice. Sometimes that is right (two doses, two units), "
                        "often it is a duplicate. Ask the billing office to confirm you received it twice.",
                        c.cents,
                        [_ev(s), _ev(c)],
                        [s.row, c.row],
                    )
                )
                break
        seen.append(c)
    return out


def _col_sum(items: list[Item], col: str) -> int:
    return sum(i.cents for i in items if i.column == col)


def _totals(p: Parsed) -> list[Finding]:
    out = []
    for s in p.sections:
        if s.printed_charges is None or not s.charges:
            continue
        cols = {k for k in s.printed if k.startswith("charge:") and any(i.column == k[7:] and i.kind == "charge" for i in s.items)}
        if cols:
            for col in cols:
                listed = _col_sum(s.charges, col[7:])
                if abs(listed - s.printed[col]) > TOL:
                    out.append(_mismatch(s, listed, s.printed[col]))
        else:
            listed = sum(i.cents for i in s.charges)
            if abs(listed - s.printed_charges) > TOL:
                out.append(_mismatch(s, listed, s.printed_charges))
    # a grand total row
    if p.grand_charges is not None and p.charges:
        printed_cols = {k for k in p.grand if k.startswith("charge:") and any(i.column == k[7:] and i.kind == "charge" for i in p.charges)}
        pairs = [(_col_sum(p.charges, k[7:]), p.grand[k]) for k in printed_cols] or [(sum(i.cents for i in p.charges), p.grand_charges)]
        for listed, printed in pairs:
            if abs(listed - printed) > TOL:
                out.append(
                    Finding(
                        "total_mismatch",
                        "problem" if listed < printed else "check",
                        "The charges don't add up to the total",
                        f"The lines on this bill add up to {fmt(listed)}, but the total row says {fmt(printed)}. "
                        "Ask the billing office which number is right before you pay.",
                        abs(printed - listed),
                        [f"Lines: {fmt(listed)}", f"Printed total: {fmt(printed)}"],
                    )
                )
    return out


def _mismatch(s: Section, listed: int, printed: int) -> Finding:
    where = f" for {s.title}" if s.title else ""
    return Finding(
        "total_mismatch",
        "problem" if printed > listed else "check",
        f"The charges{where} don't add up",
        f"The charge lines add up to {fmt(listed)}, but the total printed under them is {fmt(printed)}"
        f" ({fmt(abs(printed - listed))} {'more' if printed > listed else 'less'}). Ask which is right before paying.",
        abs(printed - listed),
        [*(_ev(i) for i in s.charges[:12]), f"Printed total: {fmt(printed)}"],
    )


def _balances(p: Parsed) -> list[Finding]:
    out = []
    for s in p.sections:
        if s.printed_balance is None or not s.charges:
            continue
        from_lines = sum(i.cents for i in s.charges) - sum(i.cents for i in s.credits) - s.pending
        options = [from_lines]
        if s.printed_charges is not None and s.printed_credits is not None:
            options.append(s.printed_charges - s.printed_credits - s.pending)
        if all(abs(s.printed_balance - o) > TOL for o in options):
            gap = s.printed_balance - from_lines
            where = f" for {s.title}" if s.title else ""
            out.append(
                Finding(
                    "balance_math",
                    "problem" if gap > 0 else "check",
                    f"The balance{where} doesn't match the charges and payments",
                    f"Charges {fmt(sum(i.cents for i in s.charges))} minus payments and adjustments "
                    f"{fmt(sum(i.cents for i in s.credits) + s.pending)} is {fmt(from_lines)}, but the bill says you owe "
                    f"{fmt(s.printed_balance)}. Ask the billing office to explain the {fmt(abs(gap))} difference.",
                    abs(gap),
                )
            )
    # a single list of lines with totals at the end (no balance per visit)
    has_section_balance = any(s.printed_balance is not None for s in p.sections)
    if not has_section_balance and p.amount_due is not None and p.charges and not out:
        expected = sum(i.cents for i in p.charges) - sum(i.cents for i in p.credits) - p.pending + p.previous_balance
        unapplied = sum(p.unapplied)
        printed_based = None
        if p.grand_charges is not None and p.grand_credits is not None:
            printed_based = p.grand_charges - p.grand_credits - p.pending + p.previous_balance
        ok = [expected, expected - unapplied] + ([printed_based, printed_based - unapplied] if printed_based is not None else [])
        if all(abs(p.amount_due - o) > TOL for o in ok) and len(p.sections) == 1:
            gap = p.amount_due - expected
            out.append(
                Finding(
                    "balance_math",
                    "problem" if gap > 0 else "check",
                    "The amount due doesn't match the charges and payments",
                    f"Charges minus payments and adjustments on this bill come to {fmt(expected)}, but it asks for "
                    f"{fmt(p.amount_due)}. Ask the billing office to explain the {fmt(abs(gap))} difference.",
                    abs(gap),
                )
            )
    return out


def _unapplied(p: Parsed) -> list[Finding]:
    if not p.unapplied or p.amount_due is None:
        return []
    x = sum(p.unapplied)
    balances = [s.printed_balance for s in p.sections if s.printed_balance is not None]
    if balances and len(balances) == len([s for s in p.sections if s.charges]):
        owed = sum(balances)
    elif p.grand_balance is not None:
        owed = p.grand_balance
    else:
        owed = sum(i.cents for i in p.charges) - sum(i.cents for i in p.credits) - p.pending + p.previous_balance
    if abs(p.amount_due - owed) <= TOL:
        return [
            Finding(
                "unapplied_payment",
                "problem",
                f"A {fmt(x)} payment isn't taken off what you owe",
                f"The bill shows {fmt(x)} received but not yet applied, and the amount due ({fmt(p.amount_due)}) still includes it. "
                f"If that payment is yours, you may only owe {fmt(p.amount_due - x)}. Ask them to apply it before you pay.",
                x,
            )
        ]
    if abs(p.amount_due - (owed - x)) <= TOL:
        return []
    return [
        Finding(
            "unapplied_payment_note",
            "info",
            f"{fmt(x)} received but not yet applied",
            "Make sure this payment ends up credited to your account.",
            x,
        )
    ]


def _stay(p: Parsed, ctx: Context, charges: list[Item]) -> list[Finding]:
    adm = ctx.admitted or p.admitted
    dis = ctx.discharged or p.discharged
    if not adm or not dis:
        return []
    out = []
    late = [c for c in charges if c.date and c.cents > 0 and (c.date > dis or c.date < adm - timedelta(days=3))]
    if late:
        total = sum(c.cents for c in late)
        out.append(
            Finding(
                "date_outside_stay",
                "problem",
                f"{len(late)} charge{'s' if len(late) > 1 else ''} dated outside your stay",
                f"You were in the hospital from {adm.strftime('%m/%d/%Y')} to {dis.strftime('%m/%d/%Y')}. "
                "These charges are dated outside that stay. Ask what they are for; if you weren't there, ask for them to be removed.",
                total,
                [_ev(c) for c in late],
                [c.row for c in late],
            )
        )
    return out


ROOM = re.compile(r"room\s*(and|&)\s*board|semi-?private|private room|\bward\b|\bicu\b|intensive care", re.I)


def _room_nights(p: Parsed, ctx: Context, charges: list[Item]) -> list[Finding]:
    adm = ctx.admitted or p.admitted
    dis = ctx.discharged or p.discharged
    if not adm or not dis:
        return []
    nights = (dis - adm).days
    room = [c for c in charges if ROOM.search(c.desc)]
    units = sum(c.units or 0 for c in room)
    if nights >= 0 and units > nights:
        rates = {c.cents // c.units for c in room if c.units}
        extra = (units - nights) * rates.pop() if len(rates) == 1 else 0  # only when every night is priced the same
        return [
            Finding(
                "room_nights",
                "problem",
                f"Charged for {units} nights, stayed {nights}",
                "Hospitals charge room and board per night, and the day you leave is usually not charged. "
                f"Ask them to remove the extra night{'s' if units - nights > 1 else ''}.",
                extra,
                [_ev(c) for c in room],
                [c.row for c in room],
            )
        ]
    return []


FLAG_SEVERITIES = ("problem", "check")


def flags(findings: list[Finding]) -> list[str]:
    return sorted({f.code for f in findings if f.severity in FLAG_SEVERITIES})
