"""Score Itemize on the public sample bills (data/real). The PDFs are fetched separately (see manifest.json).

python eval/run_real.py --split dev
python eval/run_real.py --split test --final
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from itemize import checks  # noqa: E402
from itemize.layout import Row, from_boxes  # noqa: E402
from itemize.parse import parse  # noqa: E402
from itemize.read import read_pdf  # noqa: E402

RAW = ROOT / "data" / "raw" / "public"


def cached_ocr(doc_id: str):
    def fn(img: Any, k: int) -> list[Row]:
        f = ROOT / "cache" / "ocr" / "real" / f"{doc_id}-{k}.json"
        if f.exists():
            d = json.loads(f.read_text(encoding="utf-8"))
        else:
            from itemize import ocr

            q, t, s = ocr.boxes(img)
            d = {"boxes": q, "texts": t, "scores": s}
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(d), encoding="utf-8")
        return from_boxes(d["boxes"], d["texts"], d["scores"], k)

    return fn


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--rows", action="store_true", help="print what was read")
    ap.add_argument("--findings", action="store_true", help="print every finding")
    a = ap.parse_args()
    if a.split == "test" and not a.final:
        sys.exit("The test split is scored once, with --final.")
    manifest = {d["id"]: d for d in json.loads((ROOT / "data/real/manifest.json").read_text(encoding="utf-8"))["documents"]}
    truth = {d["id"]: d for d in json.loads((ROOT / "data/real/truth.json").read_text(encoding="utf-8"))["documents"]}
    results = []
    for doc_id, m in manifest.items():
        if m["split"] != a.split or (a.only and doc_id != a.only):
            continue
        data = (RAW / f"{doc_id}.pdf").read_bytes()
        assert hashlib.sha256(data).hexdigest() == m["sha256"], doc_id
        reading = read_pdf(data, m["pages"], ocr_page=cached_ocr(doc_id))
        p = parse(reading.rows)
        findings = checks.run(p)
        found = checks.flags(findings)
        if a.findings:
            for f in findings:
                print(f"   * {doc_id} {f.code} [{f.severity}] {f.title} :: {f.detail}")
        t = truth[doc_id]
        if a.rows:
            for r in reading.rows:
                print("   |", r.text)
        res: dict[str, Any] = {"id": doc_id, "source": reading.source, "kind": p.kind, "kind_ok": p.kind == t["kind"]}
        if t["kind"] == "eob":
            got = p.eob_you_owe / 100 if p.eob_you_owe is not None else None
            res.update({"you_owe": got, "you_owe_truth": t["you_owe"], "due_ok": got == t["you_owe"]})
        else:
            due = p.amount_due / 100 if p.amount_due is not None else None
            got_lines = [(c.date.isoformat() if c.date else None, round(c.cents / 100, 2)) for c in p.charges]
            want = [(c["date"], c["amount"]) for c in t["charges"]]
            pool = Counter(want)
            hit = 0
            for g in got_lines:
                if pool[g] > 0:
                    pool[g] -= 1
                    hit += 1
            pool_a = Counter(x[1] for x in want)
            hit_a = 0
            for g in got_lines:
                if pool_a[g[1]] > 0:
                    pool_a[g[1]] -= 1
                    hit_a += 1
            res.update(
                {
                    "due": due,
                    "due_truth": t["amount_due"],
                    "due_ok": due == t["amount_due"],
                    "lines_truth": len(want),
                    "lines_found": len(got_lines),
                    "lines_matched": hit,
                    "amounts_matched": hit_a,
                    "missed": [list(x) for x in (Counter(want) - Counter(got_lines)).elements()],
                    "extra": [list(x) for x in (Counter(got_lines) - Counter(want)).elements()],
                }
            )
        res.update({"flags_truth": t["flags"], "flags_found": found, "flags_ok": set(found) == set(t["flags"])})
        results.append(res)
        print(json.dumps(res))
    lt = sum(r.get("lines_truth", 0) for r in results)
    summary = {
        "documents": len(results),
        "kind_correct": sum(r["kind_ok"] for r in results),
        "amount_due_correct": sum(r["due_ok"] for r in results),
        "line_recall": round(sum(r.get("lines_matched", 0) for r in results) / lt, 3) if lt else None,
        "line_precision": round(sum(r.get("lines_matched", 0) for r in results) / max(1, sum(r.get("lines_found", 0) for r in results)), 3),
        "amount_recall": round(sum(r.get("amounts_matched", 0) for r in results) / lt, 3) if lt else None,
        "flags_exact": sum(r["flags_ok"] for r in results),
        "expected_flags_found": f"{sum(len(set(r['flags_truth']) & set(r['flags_found'])) for r in results)}/{sum(len(r['flags_truth']) for r in results)}",
        "false_alarms": sum(len(set(r["flags_found"]) - set(r["flags_truth"])) for r in results),
    }
    print(json.dumps(summary, indent=1))
    if not a.only:
        out = ROOT / "eval" / "reports" / f"real-{a.split}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"summary": summary, "documents": results}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
