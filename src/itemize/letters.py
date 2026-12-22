"""Letters the patient can copy, fill in and send. Plain words; every claim in them comes from the checks or the rules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from itemize.checks import Finding
from itemize.money import fmt

BLANK_NAME = "[Your name]"
BLANK_ACCOUNT = "[Account number from the bill]"


@dataclass
class Letter:
    kind: str
    title: str
    body: str


def _head(provider: str, account: str, name: str, today: date) -> str:
    return (
        f"{today.strftime('%B %d, %Y').replace(' 0', ' ')}\n\n"
        f"To: Billing office, {provider or '[Hospital or provider name]'}\n"
        f"Re: Account {account or BLANK_ACCOUNT}, patient {name or BLANK_NAME}\n\n"
    )


def _sign(name: str) -> str:
    return f"\nThank you,\n\n{name or BLANK_NAME}\n[Phone or email]\n"


def itemized(provider: str = "", account: str = "", name: str = "", today: date | None = None) -> Letter:
    today = today or date.today()
    body = (
        _head(provider, account, name, today)
        + (
            "Please send me a complete itemized bill for this account. For each charge, please list the date of service, the "
            "billing code (CPT, HCPCS or revenue code), a description, the quantity and the price.\n\n"
            "Please also send any Explanation of Benefits or insurance payment details you have for this account.\n\n"
            "I am reviewing the bill and ask that you place the account on hold, with no collection activity or late fees, "
            "until I have received the itemized bill and had time to review it.\n"
            "(If you have Medicare: Under section 1806(b) of the Social Security Act, a Medicare patient can request an itemized "
            "statement, which must be provided within 30 days.)\n"
        )
        + _sign(name)
    )
    return Letter("itemized", "Ask for an itemized bill", body)


def dispute(findings: list[Finding], provider: str = "", account: str = "", name: str = "", today: date | None = None) -> Letter:
    today = today or date.today()
    points = [f for f in findings if f.severity in ("problem", "check") and f.code not in ("eob", "ask_itemized")]
    lines = []
    for n, f in enumerate(points, 1):
        lines.append(f"{n}. {f.title}. {f.detail}")
        lines += [f"     {e}" for e in f.evidence[:6]]
    at_stake = sum(f.cents for f in points if f.severity == "problem")
    body = (
        _head(provider, account, name, today)
        + (
            "I have reviewed my bill and found the following problems:\n\n"
            + "\n".join(lines)
            + "\n\n"
            + (f"Together these may come to {fmt(at_stake)}. " if at_stake else "")
            + "Please review these items, correct the bill and send me an updated itemized statement. Please hold the account, with no "
            "collection activity or late fees, while this is reviewed.\n"
        )
        + _sign(name)
    )
    return Letter("dispute", "Dispute the errors", body)


def nsa(provider: str = "", account: str = "", name: str = "", eob_amount: int | None = None, today: date | None = None) -> Letter:
    today = today or date.today()
    owe = f" My Explanation of Benefits shows my in-network cost sharing is {fmt(eob_amount)}." if eob_amount is not None else ""
    body = (
        _head(provider, account, name, today)
        + (
            "This bill charges me more than my in-network cost sharing for care protected by the No Surprises Act "
            "(42 U.S.C. 300gg-131 for emergency care, 300gg-132 for out-of-network clinicians at in-network facilities, "
            f"300gg-135 for air ambulance).{owe}\n\n"
            "Under the law you may not bill me for the difference between your charges and what my plan paid. Please correct the "
            "bill to my in-network cost sharing and send me the corrected statement. Please do not send this account to collections "
            "while it is being corrected.\n\n"
            "If this is not resolved, I will file a complaint with the No Surprises Help Desk (1-800-985-3059).\n"
        )
        + _sign(name)
    )
    return Letter("nsa", "Surprise bill: ask for in-network cost sharing", body)


def gfe(estimate: float, billed: float, provider: str = "", account: str = "", name: str = "", today: date | None = None) -> Letter:
    today = today or date.today()
    body = (
        _head(provider, account, name, today)
        + (
            f"You gave me a good faith estimate of ${estimate:,.2f} for this care. Your bill is ${billed:,.2f}, which is "
            f"${billed - estimate:,.2f} more.\n\n"
            "Because the bill is at least $400 over the estimate, I am entitled to use the federal patient-provider dispute "
            "resolution process. Before I do, I am asking you to reduce the bill to the estimated amount.\n\n"
            "Please do not send this bill to collections or add late fees while this is being resolved.\n"
        )
        + _sign(name)
    )
    return Letter("gfe", "Billed far over your estimate", body)


def assistance(provider: str = "", account: str = "", name: str = "", today: date | None = None) -> Letter:
    today = today or date.today()
    body = (
        _head(provider, account, name, today)
        + (
            "Please send me your financial assistance policy, its plain-language summary and an application, and apply them to "
            "this account.\n\n"
            "I understand that nonprofit hospitals must accept applications for at least 240 days after the first bill after "
            "discharge, and must pause extraordinary collection actions while an application is being considered. Please place this "
            "account on hold while I apply.\n\n"
            "If I qualify, please also refund any amount I have already paid above what I owe under the policy.\n"
        )
        + _sign(name)
    )
    return Letter("assistance", "Apply for financial assistance", body)
