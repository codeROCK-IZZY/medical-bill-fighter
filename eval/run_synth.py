"""Score Itemize on the synthetic statements.

    python eval/run_synth.py --split dev --path text
    python eval/run_synth.py --split dev --path ocr      # reads the page images; OCR boxes are cached
    python eval/run_synth.py --split test --path ocr --final

The test split is scored once, with --final, after the parser is frozen.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from itemize import checks  # noqa: E402
from itemize.layout import Row, from_boxes, from_text  # noqa: E402
from itemize.parse import parse  # noqa: E402


def ocr_rows(img: Path, cache: Path) -> list[Row]:
    f = cache / (img.stem + ".json")
    if f.exists():
        d = json.loads(f.read_text(encoding="utf-8"))
    else:
        from PIL import Image

        from itemize import ocr

        q, t, s = ocr.boxes(Image.open(img))
        d = {"boxes": q, "texts": t, "scores": s}
        cache.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(d), encoding="utf-8")
    return from_boxes(d["boxes"], d["texts"], d["scores"])


def match(got: list[tuple[str | None, float]], want: list[tuple[str | None, float]]) -> tuple[int, int, int]:
    """Multiset matching on (date, amount). Returns matched, got, want."""
    pool = Counter(want)
    hit = 0
    for g in got:
        if pool[g] > 0:
            pool[g] -= 1
            hit += 1
    return hit, len(got), len(want)


def score(split: str, path: str) -> dict:
    d = ROOT / "cache" / "synth" / split
    truth = [json.loads(line) for line in (d / "truth.jsonl").open(encoding="utf-8")]
    per_doc = []
    t0 = time.time()
    for t in truth:
        rows = (
            from_text((d / t["text"]).read_text(encoding="utf-8"))
            if path == "text"
            else ocr_rows(d / t["image"], ROOT / "cache" / "ocr" / split)
        )
        p = parse(rows)
        ctx = checks.Context(
            admitted=date.fromisoformat(t["context"]["admitted"]) if t["context"] else None,
            discharged=date.fromisoformat(t["context"]["discharged"]) if t["context"] else None,
        )
        found = checks.flags(checks.run(p, ctx))
        got = [(c.date.isoformat() if c.date else None, round(c.cents / 100, 2)) for c in p.charges]
        want = [(c["date"], c["amount"]) for c in t["charges"]]
        m, g, w = match(got, want)
        ma, _, _ = match([(None, a) for _, a in got], [(None, a) for _, a in want])
        due = p.amount_due / 100 if p.amount_due is not None else None
        per_doc.append(
            {
                "id": t["id"],
                "layout": t["layout"],
                "problem": t["problem"],
                "expected": t["flags"],
                "found": found,
                "due_ok": due == t["amount_due"],
                "due": due,
                "due_truth": t["amount_due"],
                "lines_matched": m,
                "lines_found": g,
                "lines_truth": w,
                "amounts_matched": ma,
            }
        )
    return summarize(per_doc, split, path, time.time() - t0)


def summarize(per_doc: list[dict], split: str, path: str, seconds: float) -> dict:
    def block(docs: list[dict]) -> dict:
        lm = sum(x["lines_matched"] for x in docs)
        lf = sum(x["lines_found"] for x in docs)
        lt = sum(x["lines_truth"] for x in docs)
        am = sum(x["amounts_matched"] for x in docs)
        clean = [x for x in docs if not x["problem"]]
        by_problem = defaultdict(lambda: [0, 0])
        for x in docs:
            if x["problem"]:
                by_problem[x["problem"]][1] += 1
                by_problem[x["problem"]][0] += int(set(x["expected"]) <= set(x["found"]))
        extra = sum(len(set(x["found"]) - set(x["expected"])) for x in docs)
        return {
            "statements": len(docs),
            "amount_due_correct": round(sum(x["due_ok"] for x in docs) / len(docs), 3),
            "line_recall": round(lm / lt, 3) if lt else None,
            "line_precision": round(lm / lf, 3) if lf else None,
            "amount_recall": round(am / lt, 3) if lt else None,
            "problems_caught": {k: f"{v[0]}/{v[1]}" for k, v in sorted(by_problem.items())},
            "problems_caught_total": f"{sum(v[0] for v in by_problem.values())}/{sum(v[1] for v in by_problem.values())}",
            "clean_with_false_alarm": f"{sum(1 for x in clean if x['found'])}/{len(clean)}",
            "false_alarms_all_statements": extra,
        }

    layouts = sorted({x["layout"] for x in per_doc})
    return {
        "split": split,
        "path": path,
        "seconds": round(seconds, 1),
        "overall": block(per_doc),
        "by_layout": {lay: block([x for x in per_doc if x["layout"] == lay]) for lay in layouts},
        "misses": [
            x for x in per_doc if not x["due_ok"] or set(x["found"]) != set(x["expected"]) or x["lines_matched"] != x["lines_truth"]
        ],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--path", choices=["text", "ocr"], required=True)
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--show", type=int, default=15)
    a = ap.parse_args()
    if a.split == "test" and not a.final:
        sys.exit("The test split is scored once, with --final.")
    rep = score(a.split, a.path)
    out = ROOT / "eval" / "reports" / f"synth-{a.split}-{a.path}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print(json.dumps({k: rep[k] for k in ("split", "path", "seconds", "overall")}, indent=1))
    for lay, b in rep["by_layout"].items():
        print(lay, json.dumps(b))
    for x in rep["misses"][: a.show]:
        print("MISS", json.dumps(x))


if __name__ == "__main__":
    main()
