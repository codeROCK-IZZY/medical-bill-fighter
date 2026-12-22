import json
from datetime import date
from pathlib import Path

from itemize import assistance
from itemize.rights import assess

CASES = json.loads((Path(__file__).resolve().parents[1] / "eval" / "rights_cases.json").read_text(encoding="utf-8"))["cases"]
INFO = {"in_network", "waiver_maybe_valid", "gfe_missing", "ppdr_not_eligible", "urgent_care"}


def test_cms_scenarios() -> None:
    for c in CASES:
        got = {r.code for r in assess(c["answers"], date(2026, 12, 22))} - INFO
        assert got == set(c["expect"]), c["id"]


def test_ppdr_deadline_and_threshold() -> None:
    r = assess({"coverage": "none", "gfe_total": 300, "bill_total": 700, "bill_date": "2026-08-03"})
    assert r[0].code == "ppdr_eligible" and "December 1, 2026" in r[0].deadline
    r = assess({"coverage": "none", "gfe_total": 300, "bill_total": 699.99})
    assert r[0].code == "ppdr_not_eligible"


def test_poverty_line() -> None:
    assert assistance.poverty_line(1) == 15960
    assert assistance.poverty_line(4) == 15960 + 3 * 5680
    assert assistance.poverty_line(2, "AK") == 19950 + 7100
    assert assistance.standing(3, 27320).percent == 100
