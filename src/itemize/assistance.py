"""Hospital financial assistance: where a household stands against the federal poverty guidelines.

Nonprofit hospitals (more than half of US hospitals) must follow IRS section 501(r): a written financial
assistance policy, published; no more than the amounts generally billed to insured patients for people
who qualify; an application window of at least 240 days from the first bill after discharge; refunds
of overpayments. Each hospital sets its own income limits, so this module reports the household's
percentage of the poverty line and leaves the yes/no to the hospital's policy.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources

_P = json.loads(resources.files("itemize").joinpath("data/poverty.json").read_text(encoding="utf-8"))


def poverty_line(household: int, state: str = "") -> int:
    region = state.upper() if state.upper() in ("AK", "HI") else "contiguous"
    first, extra = _P["first_person_and_each_extra"][region]
    return int(first + extra * (max(1, household) - 1))


@dataclass
class Standing:
    percent: int
    poverty_line: int
    year: int
    text: str


def standing(household: int, annual_income: float, state: str = "") -> Standing:
    line = poverty_line(household, state)
    pct = round(100 * max(0.0, annual_income) / line)
    if pct <= 200:
        hint = "At this level many hospitals give free or heavily discounted care. Apply."
    elif pct <= 400:
        hint = "Many hospitals give partial discounts at this level. It is worth applying."
    else:
        hint = "Some hospitals still help at this level, especially with large bills compared with income. Check the policy."
    return Standing(
        pct,
        line,
        int(_P["year"]),
        f"Your household income is about {pct}% of the {_P['year']} federal poverty guideline "
        f"(${line:,} a year for {household} {'person' if household == 1 else 'people'}). {hint}",
    )


RULES = [
    "Nonprofit hospitals must have a written financial assistance policy and publish it, usually on their website, with "
    "a plain-language summary.",
    "If you qualify, they can't charge you more than the amounts they generally bill people with insurance.",
    "You can apply for at least 240 days after the first bill sent after you leave the hospital.",
    "Once you apply, they must pause serious collection actions (credit reporting, lawsuits, liens) while they decide.",
    "If you're approved after paying, they must refund what you paid above what you owe under the policy (unless it is under $5).",
    "Many states have their own charity care laws, and they can be broader than the federal rules.",
]
SOURCES = ["Internal Revenue Code section 501(r) and Treasury regulations 26 CFR 1.501(r)-4 to -6", _P["source"]]
