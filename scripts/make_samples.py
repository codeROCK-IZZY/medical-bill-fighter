"""Draw the demo bills on the web page. All made up: no real patient, hospital or account."""

from __future__ import annotations

import random
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))

import synth  # noqa: E402
from synth import Charge, Credit, Statement, Visit  # noqa: E402

OUT = ROOT / "src" / "itemize" / "web" / "samples"
FONTS = Path(sys.argv[1] if len(sys.argv) > 1 else "C:/Windows/Fonts")


def cents(x: float) -> int:
    return round(x * 100)


def er_visit() -> None:
    d = date(2026, 10, 3)
    v = Visit(d, d, "Emergency Visit #482113 - Emergency Medicine", False)
    for desc, amt in [
        ("EMERGENCY ROOM - GENERAL", 1912.50),
        ("CT SCAN - HEAD", 2840.00),
        ("CT SCAN - HEAD", 2840.00),
        ("LABORATORY - CHEMISTRY", 351.00),
        ("PHARMACY - GENERAL", 86.40),
        ("IV THERAPY", 412.00),
    ]:
        v.charges.append(Charge(d, desc, cents(amt)))
    pay = date(2026, 10, 29)
    v.credits += [
        Credit(pay, "SUMMIT PPO PAYMENT", cents(3120.00), "ins_pay"),
        Credit(pay, "SUMMIT PPO CONTRACTUAL ADJUSTMENT", cents(4421.90), "adj"),
    ]
    st = Statement(
        "sample-001", "A", None, "Cedar Hill Hospital", date(2026, 11, 12), [v], unapplied=cents(150.00), unapplied_subtracted=False
    )
    rows = synth.layout_A(st)
    synth.to_png(rows, OUT / "er-visit.png", FONTS, "arial", True, random.Random(4))
    (OUT / "er-visit.png").unlink(missing_ok=True)


def hospital_stay() -> None:
    a, b = date(2026, 9, 14), date(2026, 9, 17)
    v = Visit(a, b, "Inpatient Visit #730091 - General Surgery", True)
    v.charges += [
        Charge(a, "ROOM AND BOARD - SEMI-PRIVATE", cents(2650.00 * 4), 4, "0120"),
        Charge(a, "OPERATING ROOM SERVICES", cents(8420.00), 1, "0360"),
        Charge(a, "ANESTHESIA", cents(1840.00), 1, "0370"),
        Charge(a, "RECOVERY ROOM", cents(1210.00), 1, "0710"),
        Charge(date(2026, 9, 15), "PHARMACY - GENERAL", cents(388.20), 1, "0250"),
        Charge(date(2026, 9, 15), "LABORATORY - HEMATOLOGY", cents(164.00), 1, "0305"),
        Charge(date(2026, 9, 19), "PHYSICAL THERAPY EVALUATION", cents(295.00), 1, "0424"),
    ]
    pay = date(2026, 10, 20)
    v.credits += [
        Credit(pay, "NORTHSTAR HEALTH PLAN PAYMENT", cents(9850.00), "ins_pay"),
        Credit(pay, "NORTHSTAR HEALTH PLAN CONTRACTUAL ADJUSTMENT", cents(12457.20), "adj"),
    ]
    st = Statement("sample-002", "F", None, "Riverbend Medical Center", date(2026, 11, 2), [v])
    synth.to_png(synth.layout_F(st), OUT / "hospital-stay.png", FONTS, "times", False, random.Random(5))


def anesthesia() -> None:
    d = date(2026, 8, 21)
    v = Visit(d, d, "Professional Services - Dr. Lindqvist, Anesthesiology", False)
    v.charges += [Charge(d, "ANESTHESIA SERVICES", cents(2400.00))]
    v.credits += [Credit(date(2026, 9, 18), "LAKEVIEW INSURANCE PAYMENT", cents(450.00), "ins_pay")]
    st = Statement("sample-003", "C", None, "Valley Anesthesia Partners", date(2026, 10, 1), [v])
    synth.to_png(synth.layout_C(st), OUT / "anesthesia.png", FONTS, "tahoma", False, random.Random(6))


def summary() -> None:
    d = date(2026, 7, 9)
    v = Visit(d, d, "Outpatient Visit #210044 - Orthopedics", False)
    v.charges += [Charge(d, "CLINIC VISIT", cents(850.00))]
    st = Statement("sample-004", "B", None, "Harbor View Clinic", date(2026, 8, 3), [v], summary_only=True)
    synth.to_png(synth.layout_B(st), OUT / "summary.png", FONTS, "segoeui", False, random.Random(7))


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    er_visit()
    hospital_stay()
    anesthesia()
    summary()
    for f in sorted(OUT.iterdir()):
        print(f.name, f.stat().st_size)
