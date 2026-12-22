"""Which billing protections apply, from a few questions the bill itself can't answer.

Federal rules only: the No Surprises Act (42 U.S.C. 300gg-131, -132, -135) and the good faith estimate
dispute process for uninsured and self-pay patients. Many states add stronger protections; the
answers say so instead of guessing at state law.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

HELP_DESK = "1-800-985-3059"
RIGHTS_URL = "https://www.cms.gov/medical-bill-rights"
DISPUTE_URL = "https://www.cms.gov/medical-bill-rights/help/dispute-a-bill"

FACILITIES = {"hospital", "hospital_outpatient", "critical_access", "asc"}
EMERGENCY_SITES = {"hospital", "hospital_outpatient", "critical_access", "freestanding_er"}
# Clinicians whose out-of-network bills can never be waived at an in-network facility (CMS: "ancillary services")
ANCILLARY = {
    "anesthesia",
    "radiology",
    "pathology",
    "lab",
    "neonatology",
    "assistant_surgeon",
    "hospitalist",
    "intensivist",
    "emergency_medicine",
}

QUESTIONS = {
    "coverage": ["private", "public", "none", "self_pay"],
    "care": ["emergency", "planned"],
    "setting": [
        "hospital",
        "hospital_outpatient",
        "critical_access",
        "asc",
        "freestanding_er",
        "urgent_care",
        "office_or_clinic",
        "air_ambulance",
        "ground_ambulance",
    ],
    "facility_in_network": ["yes", "no", "unknown"],
    "provider_in_network": ["yes", "no", "unknown"],
    "provider_role": [*sorted(ANCILLARY), "surgeon", "other", "unknown"],
    "signed_waiver": ["yes", "no", "unknown"],
    "post_stabilization": ["yes", "no", "unknown"],
    "could_travel_without_ambulance": ["yes", "no", "unknown"],
    "plan_covers_service": ["yes", "no", "unknown"],
}


@dataclass
class Right:
    code: str
    title: str
    detail: str
    steps: list[str] = field(default_factory=list)
    deadline: str = ""
    letter: str = ""  # which letter to offer
    sources: list[str] = field(default_factory=list)


NSA_SOURCES = [
    "No Surprises Act, 42 U.S.C. 300gg-131 (emergency), 300gg-132 (non-emergency), 300gg-135 (air ambulance)",
    "CMS, No Surprises Act: Overview of Key Consumer Protections (rev. 06/2026)",
]
NSA_STEPS = [
    "Compare the bill with your insurer's Explanation of Benefits. Under these rules you owe only the in-network cost "
    "sharing the EOB shows.",
    "Send the provider the dispute letter below and ask for a corrected bill. Don't pay the extra while it is in dispute.",
    f"Call the No Surprises Help Desk at {HELP_DESK} or file a complaint at {RIGHTS_URL}. It's free.",
    "Your state may have stronger protections: your state insurance department or consumer assistance program can tell you.",
]


def _a(ans: dict[str, object], key: str) -> str:
    v = ans.get(key)
    return str(v).strip().lower() if v not in (None, "") else "unknown"


def _num(ans: dict[str, object], key: str) -> float | None:
    v = ans.get(key)
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace("$", "").replace(",", ""))
    except ValueError:
        return None


def assess(ans: dict[str, object], today: date | None = None) -> list[Right]:
    today = today or date.today()
    cov, care, setting = _a(ans, "coverage"), _a(ans, "care"), _a(ans, "setting")
    fac_in, prov_in = _a(ans, "facility_in_network"), _a(ans, "provider_in_network")
    role, signed = _a(ans, "provider_role"), _a(ans, "signed_waiver")
    out: list[Right] = []

    if cov == "public":
        out.append(
            Right(
                "nsa_not_applicable_public",
                "Medicare, Medicaid and other public coverage have their own protections",
                "The No Surprises Act covers employer, Marketplace and other private plans. Medicare, Medicaid, CHIP, TRICARE and VA care "
                "already limit what providers can bill you: for example, providers who accept Medicaid generally cannot bill you beyond "
                "Medicaid's cost sharing, and Medicare limits what doctors can charge above its approved amount.",
                [
                    "Call the number on your Medicare or Medicaid card and ask whether this bill is allowed.",
                    "People on Medicare can ask any provider for an itemized statement, which must be sent within 30 days.",
                ],
                sources=[
                    "Social Security Act section 1806(b) (Medicare itemized statements)",
                    "CMS, Decision Tree: No Surprises Act protections, step 1",
                ],
            )
        )
        return out

    if cov in ("none", "self_pay"):
        gfe, bill = _num(ans, "gfe_total"), _num(ans, "bill_total")
        if gfe is not None and bill is not None:
            over = bill - gfe
            if over >= 400:
                bill_date = ans.get("bill_date")
                deadline = ""
                if isinstance(bill_date, str) and bill_date:
                    try:
                        due = date.fromisoformat(bill_date) + timedelta(days=120)
                        deadline = f"Start the dispute by {due.strftime('%B %d, %Y').replace(' 0', ' ')} (120 days from the bill date)."
                    except ValueError:
                        deadline = "Start the dispute within 120 calendar days of the date on the bill."
                else:
                    deadline = "Start the dispute within 120 calendar days of the date on the bill."
                out.append(
                    Right(
                        "ppdr_eligible",
                        f"You can dispute this bill: it is ${over:,.2f} over your good faith estimate",
                        "Uninsured and self-pay patients must get a good faith estimate before scheduled care. When the "
                        "bill from a provider "
                        "is at least $400 more than that provider's estimate, you can use the federal patient-provider dispute resolution "
                        "process. An independent reviewer decides what you pay. The fee is $25, and it comes off what you owe if you win.",
                        [
                            f"Start the dispute at {DISPUTE_URL}. Have the estimate and the bill ready.",
                            "While the dispute is open the provider can't send the bill to collections and must pause late fees.",
                            "You can also send the provider the letter below asking them to bill the estimated amount.",
                        ],
                        deadline,
                        "gfe",
                        ["CMS, No Surprises Act: Overview of Key Consumer Protections, pp. 19-22", "CMS, Dispute a medical bill"],
                    )
                )
            else:
                out.append(
                    Right(
                        "ppdr_not_eligible",
                        "The bill is within $400 of your estimate",
                        f"The federal dispute process starts at $400 over the good faith estimate; this bill is ${max(over, 0):,.2f} over. "
                        "You can still ask the provider for a discount or a payment plan, and check whether you qualify "
                        "for financial assistance.",
                    )
                )
        elif care == "planned":
            out.append(
                Right(
                    "gfe_missing",
                    "You should have received a good faith estimate",
                    "Providers must give uninsured and self-pay patients a written estimate when care is scheduled at "
                    "least 3 business days "
                    "ahead, or whenever you ask about cost. If you got one, enter it to see whether you can dispute the bill. If you never "
                    "got one, tell the provider and the No Surprises Help Desk.",
                    [f"Call the No Surprises Help Desk at {HELP_DESK}."],
                    sources=["CMS, No Surprises Act: Overview of Key Consumer Protections, pp. 19-21"],
                )
            )
        return out

    # private coverage from here on
    if setting == "ground_ambulance":
        out.append(
            Right(
                "ground_ambulance_not_covered",
                "Ground ambulance bills are not covered by the federal surprise billing rules",
                "The No Surprises Act protects you from air ambulance surprise bills but not ground ambulances. A "
                "growing number of states have "
                "their own ground ambulance protections, and ambulance services run by cities and counties may reduce bills for hardship.",
                [
                    "Ask your insurer to review the claim as an emergency at in-network rates.",
                    "Ask the ambulance service for an itemized bill and a hardship reduction.",
                    "Check your state's rules with your state insurance department.",
                ],
                sources=["CMS, No Surprises Act: Overview of Key Consumer Protections, p. 2"],
            )
        )
        return out

    if _a(ans, "plan_covers_service") == "no":
        out.append(
            Right(
                "nsa_not_applicable",
                "Your plan doesn't cover this service, so the surprise billing rules don't limit the bill",
                "The No Surprises Act applies only to services your plan covers. You can negotiate the price directly, ask for an itemized "
                "bill and ask about financial assistance.",
                sources=["CMS, No Surprises Act: Overview of Key Consumer Protections, pp. 2 and 16"],
            )
        )
        return out

    if setting == "air_ambulance":
        if prov_in != "yes":
            out.append(
                Right(
                    "nsa_air_ambulance",
                    "Protected: an out-of-network air ambulance can't balance-bill you",
                    "If your plan covers air ambulance, an out-of-network air ambulance company can charge you only your in-network "
                    "cost sharing. It cannot bill you for the rest.",
                    NSA_STEPS,
                    letter="nsa",
                    sources=NSA_SOURCES,
                )
            )
        return out

    if care == "emergency":
        if setting in EMERGENCY_SITES:
            if fac_in == "yes" and prov_in == "yes":
                out.append(
                    Right(
                        "in_network",
                        "Everyone was in your network",
                        "In-network providers have agreed to your plan's prices, so the bill should match what your "
                        "Explanation of Benefits "
                        "says you owe. If it asks for more, that is a billing error.",
                    )
                )
                return out
            post = _a(ans, "post_stabilization") == "yes"
            out.append(
                Right(
                    "nsa_emergency",
                    "Protected: emergency care can't be balance-billed",
                    "For emergency care at a hospital emergency department or a freestanding emergency department, out-of-network "
                    "hospitals and doctors can charge you only your in-network cost sharing (copay, coinsurance, deductible). This "
                    "includes care after you were stabilized unless you validly agreed in writing to give up the protection.",
                    NSA_STEPS,
                    letter="nsa",
                    sources=NSA_SOURCES,
                )
            )
            if signed == "yes":
                travel = _a(ans, "could_travel_without_ambulance")
                if not post or travel == "no":
                    out.append(
                        Right(
                            "waiver_invalid",
                            "The form you signed doesn't take these protections away",
                            "You can't be asked to give up surprise billing protections for care before you are stabilized. After "
                            "stabilization a waiver only counts if, among other things, you could travel to an in-network facility "
                            "without medical transport. If you needed an ambulance to move, the waiver is not valid.",
                            sources=["CMS, Overview of Key Consumer Protections, Scenarios 2 and 3"],
                        )
                    )
                else:
                    out.append(
                        Right(
                            "waiver_maybe_valid",
                            "The form you signed may cover care after you were stable",
                            "A waiver signed after you were stable can be valid if it met the federal notice rules "
                            "(given in writing, with a "
                            "good faith estimate, in your language, and you could travel to an in-network facility "
                            "without medical transport). "
                            "Ask the provider for a copy and check it with the No Surprises Help Desk.",
                            [f"Call {HELP_DESK}."],
                        )
                    )
        elif setting == "urgent_care":
            out.append(
                Right(
                    "urgent_care",
                    "Urgent care is protected only if it is licensed as an emergency department",
                    "The emergency protections cover hospital emergency departments and freestanding emergency departments. Most urgent "
                    f"care centers are neither. Ask the center how it is licensed, or call {HELP_DESK}.",
                )
            )
        return out

    # planned care
    if setting in FACILITIES and fac_in == "yes" and prov_in in ("no", "unknown"):
        out.append(
            Right(
                "nsa_nonemergency",
                "Protected: an out-of-network doctor at an in-network hospital can't balance-bill you",
                "When you have planned care at an in-network hospital, outpatient department or surgery center, out-of-network clinicians "
                "there (often anesthesia, radiology, pathology, labs, assistant surgeons) can charge you only your in-network cost sharing."
                + (" This applies only if they were out of network: check your EOB." if prov_in == "unknown" else ""),
                NSA_STEPS,
                letter="nsa",
                sources=NSA_SOURCES,
            )
        )
        if signed == "yes":
            if role in ANCILLARY:
                out.append(
                    Right(
                        "waiver_invalid",
                        "The form you signed doesn't take these protections away",
                        "Anesthesia, radiology, pathology, lab, neonatology, assistant surgeons, hospitalists and "
                        "intensivists can never ask "
                        "you to give up these protections, so a signed form doesn't count for their bills.",
                        sources=["CMS, Overview of Key Consumer Protections, Scenario 4"],
                    )
                )
            else:
                out.append(
                    Right(
                        "waiver_maybe_valid",
                        "The form you signed may let this doctor bill you more",
                        "Other out-of-network doctors can ask you to give up the protection if they gave you written "
                        "notice and a good faith "
                        "estimate at least 72 hours before care (3 hours for same-day appointments) and you signed it. If any of that "
                        f"didn't happen, the waiver may not count. Call {HELP_DESK}.",
                    )
                )
        return out
    if setting in FACILITIES and fac_in == "no":
        out.append(
            Right(
                "nsa_not_applicable",
                "Planned care at an out-of-network facility isn't covered by the surprise billing rules",
                "The protections for planned care apply at in-network hospitals and surgery centers. You can still check "
                "the bill for errors, "
                "ask your plan for an exception, negotiate, and ask about financial assistance.",
            )
        )
    elif setting in ("office_or_clinic", "urgent_care"):
        out.append(
            Right(
                "nsa_not_applicable",
                "Doctors' offices and clinics aren't covered by the surprise billing rules",
                "For planned care, the federal protections apply at hospitals, hospital outpatient departments and surgery centers. "
                "Check the bill against your EOB: an in-network office can't bill you more than the EOB says you owe.",
            )
        )
    return out
