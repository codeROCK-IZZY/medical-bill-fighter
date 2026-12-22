"""Score the rights questions on CMS's worked examples (eval/rights_cases.json)."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from itemize.rights import assess  # noqa: E402

INFORMATIONAL = {"in_network", "waiver_maybe_valid", "gfe_missing", "ppdr_not_eligible", "urgent_care"}


def main() -> None:
    cases = json.loads((ROOT / "eval/rights_cases.json").read_text(encoding="utf-8"))["cases"]
    rows, ok = [], 0
    for c in cases:
        got = sorted({r.code for r in assess(c["answers"], today=date(2026, 12, 22))} - INFORMATIONAL)
        good = got == sorted(c["expect"])
        ok += good
        rows.append({"id": c["id"], "expect": sorted(c["expect"]), "got": got, "ok": good})
        print(("PASS " if good else "FAIL ") + json.dumps(rows[-1]))
    rep = {"cases": len(cases), "correct": ok, "results": rows}
    (ROOT / "eval/reports").mkdir(parents=True, exist_ok=True)
    (ROOT / "eval/reports/rights.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print(f"{ok}/{len(cases)} CMS cases")


if __name__ == "__main__":
    main()
