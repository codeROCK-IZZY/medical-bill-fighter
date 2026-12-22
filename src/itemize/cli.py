"""Check a bill from the command line.

itemize bill.pdf
itemize photo.jpg --admitted 2026-09-14 --discharged 2026-09-17 --eob-you-owe 250
itemize bill.txt --json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from itemize import checks
from itemize.money import fmt
from itemize.read import ReadError, read_bytes
from itemize.report import build


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="itemize", description="Read a medical bill, check its math and flag likely errors.")
    ap.add_argument("file", type=Path, help="a PDF, a JPEG/PNG photo, or a text file")
    ap.add_argument("--admitted", type=date.fromisoformat, help="first day of a hospital stay (YYYY-MM-DD)")
    ap.add_argument("--discharged", type=date.fromisoformat, help="last day of a hospital stay (YYYY-MM-DD)")
    ap.add_argument("--eob-you-owe", type=float, help="what your insurer's Explanation of Benefits says you owe")
    ap.add_argument("--json", action="store_true", help="print the full report as JSON")
    a = ap.parse_args(argv)

    try:
        reading = read_bytes(a.file.read_bytes())
    except (OSError, ReadError) as e:
        print(f"itemize: {e}", file=sys.stderr)
        return 2
    ctx = checks.Context(
        admitted=a.admitted,
        discharged=a.discharged,
        eob_you_owe=round(a.eob_you_owe * 100) if a.eob_you_owe is not None else None,
    )
    report = build(reading, ctx)
    if a.json:
        print(json.dumps(report, indent=2, default=str))
        return 0

    bill = report["bill"]
    due = bill.get("amount_due")
    lines = sum(len(s["items"]) for s in bill["sections"])
    print(f"Read {lines} lines ({reading.source}). Amount due: {fmt(due) if due is not None else 'not found'}")
    findings = report["findings"]
    if not findings:
        print("No problems found in the math. That doesn't prove the bill is right; ask for an itemized bill if you have doubts.")
    for f in findings:
        print(f"\n[{f['severity']}] {f['title']}\n  {f['detail']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
