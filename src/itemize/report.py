"""One call from a reading to everything the page shows: what was read, what looks wrong, your rights, letters."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from itemize import assistance, checks, letters, rights
from itemize.parse import Parsed, parse
from itemize.read import Reading


def _d(x: date | None) -> str | None:
    return x.isoformat() if x else None


def _parsed_json(p: Parsed) -> dict[str, Any]:
    return {
        "kind": p.kind,
        "amount_due": p.amount_due,
        "amount_due_label": p.amount_due_label,
        "statement_date": _d(p.statement_date),
        "admitted": _d(p.admitted),
        "discharged": _d(p.discharged),
        "eob_you_owe": p.eob_you_owe,
        "pending": p.pending,
        "unapplied": sum(p.unapplied),
        "sections": [
            {
                "title": s.title,
                "date": _d(s.date),
                "items": [
                    {"kind": i.kind, "date": _d(i.date), "desc": i.desc, "cents": i.cents, "units": i.units, "row": i.row} for i in s.items
                ],
                "printed_charges": s.printed_charges,
                "printed_credits": s.printed_credits,
                "printed_balance": s.printed_balance,
            }
            for s in p.sections
        ],
        "charges_total": sum(i.cents for i in p.charges),
        "credits_total": sum(i.cents for i in p.credits),
    }


def build(
    reading: Reading,
    ctx: checks.Context | None = None,
    answers: Mapping[str, object] | None = None,
    household: dict[str, Any] | None = None,
    who: dict[str, str] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    today = today or date.today()
    ctx = ctx or checks.Context()
    who = who or {}
    p = parse(reading.rows)
    found = checks.run(p, ctx)
    found.sort(key=lambda f: ({"problem": 0, "check": 1, "info": 2}[f.severity], -f.cents))

    answers = dict(answers or {})
    if answers.get("coverage") in ("none", "self_pay") and not answers.get("bill_total") and p.charges:
        answers["bill_total"] = sum(i.cents for i in p.charges) / 100
    rts = rights.assess(answers, today) if answers.get("coverage") else []

    aid = None
    if household and household.get("size") and household.get("income") is not None:
        s = assistance.standing(int(household["size"]), float(household["income"]), str(household.get("state", "")))
        aid = {
            "percent": s.percent,
            "poverty_line": s.poverty_line,
            "year": s.year,
            "text": s.text,
            "rules": assistance.RULES,
            "sources": assistance.SOURCES,
        }

    prov, acct, name = who.get("provider", ""), who.get("account", ""), who.get("name", "")
    ls: list[letters.Letter] = []
    if any(f.severity in ("problem", "check") and f.code not in ("eob", "ask_itemized") for f in found):
        ls.append(letters.dispute(found, prov, acct, name, today))
    if any(f.code == "ask_itemized" for f in found) or p.kind != "eob":
        ls.append(letters.itemized(prov, acct, name, today))
    if any(r.letter == "nsa" for r in rts):
        ls.append(letters.nsa(prov, acct, name, ctx.eob_you_owe, today))
    gfe, bill = answers.get("gfe_total"), answers.get("bill_total")
    if any(r.code == "ppdr_eligible" for r in rts) and gfe is not None and bill is not None:
        ls.append(letters.gfe(float(str(gfe)), float(str(bill)), prov, acct, name, today))
    if aid or p.kind != "eob":
        ls.append(letters.assistance(prov, acct, name, today))

    return {
        "source": reading.source,
        "pages": reading.pages,
        "notes": reading.notes,
        "read": [r.text for r in reading.rows][:400],
        "bill": _parsed_json(p),
        "findings": [
            {
                "code": f.code,
                "severity": f.severity,
                "title": f.title,
                "detail": f.detail,
                "cents": f.cents,
                "evidence": f.evidence,
                "rows": f.rows,
            }
            for f in found
        ],
        "at_stake": sum(f.cents for f in found if f.severity == "problem"),
        "rights": [
            {"code": r.code, "title": r.title, "detail": r.detail, "steps": r.steps, "deadline": r.deadline, "sources": r.sources}
            for r in rts
        ],
        "assistance": aid,
        "letters": [{"kind": x.kind, "title": x.title, "body": x.body} for x in ls],
    }
