from datetime import date

from itemize import checks
from itemize.layout import Row, Token, from_boxes, from_text, split_token
from itemize.parse import parse

BILL = """
Riverbend Medical Center                                   Statement Date: 11/02/26
                                                           Amount Due: $180.78
Date        Description                         Charges        Pmts/Adjs       Patient Balance
Outpatient Visit #161981 - Family Medicine
05/08/26    ULTRASOUND                          $359.00
05/08/26    LABORATORY - CHEMISTRY              $351.00
05/08/26    MEDICAL/SURGICAL SUPPLIES           $388.84
06/02/26    SUMMIT PPO PAYMENT                                 -$210.12
06/02/26    SUMMIT PPO CONTRACTUAL ADJUSTMENT                  -$707.94
            Visit Total                         $1,098.84      -$918.06        $180.78
            Amount Due                                                         $180.78
"""


def test_reads_lines_columns_and_due() -> None:
    p = parse(from_text(BILL))
    assert p.amount_due == 18078
    assert [(c.date, c.cents) for c in p.charges] == [(date(2026, 5, 8), 35900), (date(2026, 5, 8), 35100), (date(2026, 5, 8), 38884)]
    assert sum(c.cents for c in p.credits) == 91806
    s = p.sections[0]
    assert (s.printed_charges, s.printed_credits, s.printed_balance) == (109884, 91806, 18078)
    assert checks.flags(checks.run(p)) == []


def test_catches_planted_problems() -> None:
    dup = BILL.replace(
        "05/08/26    LABORATORY - CHEMISTRY              $351.00\n", "05/08/26    LABORATORY - CHEMISTRY              $351.00\n" * 2
    )
    dup = dup.replace("$1,098.84", "$1,449.84").replace("$180.78", "$531.78")
    assert checks.flags(checks.run(parse(from_text(dup)))) == ["possible_duplicate"]
    wrong_total = BILL.replace("$1,098.84", "$1,198.84")
    assert checks.flags(checks.run(parse(from_text(wrong_total)))) == ["total_mismatch"]
    wrong_balance = BILL.replace("-$918.06        $180.78", "-$918.06        $280.78").replace("Amount Due: $180.78", "Amount Due: $280.78")
    assert "balance_math" in checks.flags(checks.run(parse(from_text(wrong_balance))))


def test_unapplied_payment_only_when_ignored() -> None:
    ignored = BILL.replace(
        "            Amount Due  ", "            Payments received not yet applied                  -$50.00\n            Amount Due  "
    )
    assert checks.flags(checks.run(parse(from_text(ignored)))) == ["unapplied_payment"]
    taken_off = ignored.replace("$180.78", "$130.78").replace("-$918.06        $130.78", "-$918.06        $180.78")
    assert checks.flags(checks.run(parse(from_text(taken_off)))) == []


def test_stay_dates_from_patient() -> None:
    p = parse(from_text(BILL))
    ctx = checks.Context(admitted=date(2026, 5, 1), discharged=date(2026, 5, 4))
    assert "date_outside_stay" in checks.flags(checks.run(p, ctx))


def test_eob_is_not_a_bill() -> None:
    eob = "EXPLANATION OF BENEFITS\nTHIS IS NOT A BILL\n" + BILL
    found = checks.run(parse(from_text(eob)))
    assert [f.code for f in found] == ["eob"]


def test_summary_only_asks_for_itemized_bill() -> None:
    text = "Account Summary\nTotal Charges        $231.00\nInsurance Payments   $206.00\nAmount Due Now       $25.00\n"
    assert checks.flags(checks.run(parse(from_text(text)))) == ["ask_itemized"]


def test_split_glued_ocr_text() -> None:
    parts = split_token(Token("December 28OFFICE/OUTPT VISIT", 0, 300, 0, 20))
    assert [p.text for p in parts] == ["December 28", "OFFICE/OUTPT VISIT"]
    parts = split_token(Token("Laboratory 1,760.00", 0, 190, 0, 20))
    assert [p.text for p in parts] == ["Laboratory", "1,760.00"]


def test_tilted_photo_rows() -> None:
    # two printed rows, rotated by about 3 degrees: rows must still come out whole
    import math

    a = math.radians(3)

    def quad(x: float, y: float, w: float) -> list[tuple[float, float]]:
        pts = [(x, y), (x + w, y), (x + w, y + 20), (x, y + 20)]
        return [(px * math.cos(a) - py * math.sin(a), px * math.sin(a) + py * math.cos(a)) for px, py in pts]

    rows = from_boxes(
        [quad(0, 0, 200), quad(900, 0, 90), quad(0, 40, 200), quad(900, 40, 90)], ["ULTRASOUND", "$359.00", "EKG", "$120.00"], [1, 1, 1, 1]
    )
    assert [r.text for r in rows] == ["ULTRASOUND $359.00", "EKG $120.00"]


def test_row_type() -> None:
    r = Row([Token("x", 0, 1, 0, 1)])
    assert r.text == "x"
