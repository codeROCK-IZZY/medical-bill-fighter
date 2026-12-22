# Itemize

Upload a medical bill as a PDF, a phone photo or pasted text. Itemize reads every line and adds the bill up again. It marks what looks wrong, such as duplicate charges, totals that don't add up, payments not taken off, charges outside your hospital stay, or a bill for more than your insurer's Explanation of Benefits says you owe. It then tells you which federal billing protections apply and writes the letters to send.

**Live demo:** https://bkm56jnwxtltzjeilh5md55g2u0ussdr.lambda-url.us-east-1.on.aws/ (free AWS Lambda. The first check after a quiet spell takes about 10 seconds to wake up, and reading a photo takes 5 to 20 seconds.)

![A three-night hospital stay checked by Itemize: charged for 4 nights and a physical therapy charge two days after discharge, both marked as likely errors, with the bill's lines below and the room charge highlighted](docs/result-desktop.png)

## Why

In KFF's 2022 survey, 41% of US adults had debt from medical or dental bills ([KFF](https://www.kff.org/health-costs/kff-health-care-debt-survey/)). In 2024 the CFPB found 15 million people with $49 billion of medical bills on their credit reports ([CFPB](https://www.consumerfinance.gov/archive/newsroom/cfpb-proposes-to-ban-medical-bills-from-credit-reports/)). Patients have real tools:

- itemized bills
- the No Surprises Act
- the good faith estimate dispute process
- the financial assistance that nonprofit hospitals must offer

But most people don't know which of these applies to their bill, and checking a bill by hand is slow. Itemize does the checking and writes the paperwork.

## What it checks

| Check | What it looks for |
|---|---|
| Listed twice | same service, date and price more than once |
| Total doesn't add up | the lines in a section don't sum to the total printed under them |
| Balance math | charges minus payments and adjustments doesn't equal the balance it asks for |
| Payment not taken off | a payment "received, not yet applied" that is still in the amount due |
| Still with insurance | part of the bill is marked pending with the insurer |
| Summary only | no line items: ask for an itemized bill |
| Outside your stay | charges dated after discharge (or well before admission), when you give the dates |
| Room nights | more room-and-board nights than nights you stayed |
| More than the EOB | the bill asks for more than your insurer's EOB says you owe |

**Rights.** Itemize asks a few questions: your coverage, whether it was an emergency, where the care was, who was in network, and whether you signed a waiver. From the answers it says whether these apply to you:

- the No Surprises Act's emergency, non-emergency and air ambulance protections (42 U.S.C. 300gg-131, -132, -135)
- whether a signed waiver can count (it can't for anesthesia, radiology, pathology and the other ancillary clinicians)
- the $400-over-estimate dispute for uninsured patients
- the right to a Medicare itemized statement within 30 days

It also says when the federal rules don't help: ground ambulances, Medicare and Medicaid.

**Help paying.** For nonprofit hospitals it explains the IRC 501(r) rules: a written financial assistance policy, no more than insured patients pay, a 240-day window to apply, and collections paused while an application is open. It shows where the household stands against the 2026 HHS poverty guidelines.

**Letters.** It writes up to five letters, each ready to copy or download:
- a dispute listing each finding with its evidence lines
- a request for an itemized bill
- a No Surprises Act request for in-network cost sharing
- a good faith estimate dispute notice
- a financial assistance application letter

There's no LLM in the loop. Every sentence about the law is fixed text with a source. The arithmetic is done in integer cents.

## Results

Everything was frozen before the held-out sets were scored, and each set was scored once:
- the split and the answers: commit `910079e`
- the reader, parser and checks: commit `0319934`

Reports are in `eval/reports/`.

### Synthetic statements

`eval/synth.py` draws statements in 8 layouts. Each statement has seven kinds of planted problem, and about 40% are clean. The layouts vary:
- column layouts and how credits are printed
- date and money formats
- revenue-code lines
- stacked headers
- photo-like JPEGs (tilted, blurred, uneven light)

Layouts A to D were used for building. E to H were only scored at the end.

| Held-out (layouts E-H, 160 statements) | Pasted text | Photo / image (OCR) |
|---|---|---|
| Amount due read correctly | **160/160** | **160/160** |
| Charge lines found (recall / precision) | 100% / 100% | 100% / 100% |
| Planted problems caught | **94/96** | 88/96 |
| Clean statements wrongly flagged | 2/64 | 12/64 |

Misses on the text path:
- **Two of 16 balance-math errors (layout E).** The visit balance sits under a wide "Patient Balance" header. It was assigned to the neighbouring "Patient Pmts/Adjs" column, so the balance check had nothing to compare.
- **8 false `total_mismatch` flags, two on clean statements (layout G).** This layout wraps long descriptions onto a second line. A wrapped line reading just "SERVICES" was taken for a new section heading, which split a visit in two.

Both are parser bugs found by the held-out run. They are left in, so the numbers stay honest.

The images add one more failure, all on layout E:
- OCR glued two header labels into one word ("Insurance Pmts/AdjsPatient Pmts/Adjs"), so the insurance-payments column was lost.
- That layout prints payments without a minus sign, so they were dropped instead of subtracted.
- The result was false balance alarms on 10 of 16 clean layout E statements, and 6 missed pending or unapplied amounts.

The other image layouts, including the photo-like one, matched the text path. The full run took 24 minutes on a laptop CPU (about 9 s a page).

I wrote both the generator and the parser, so treat these numbers as a check that the arithmetic and layout handling work, not as real-world accuracy.

### Real sample bills

Hospitals publish annotated sample statements to explain their bills. 14 of them are listed by URL and sha256 in [`data/real/manifest.json`](data/real/manifest.json). They aren't redistributed. They were transcribed by hand into [`truth.json`](data/real/truth.json) before any parser code.

| | Dev (6, used while building) | **Held-out test (8, scored once)** |
|---|---|---|
| Bill or EOB told apart | 6/6 | 8/8 |
| Amount due read correctly | 6/6 | **8/8** |
| Line amounts found | 97% | 96% |
| Lines found with the right date | 80% | 72% |
| Expected problems found | 3/3 | 3/4 |
| Correct bills wrongly flagged | 1 of 3 | **3 of 5** |

The held-out result that matters most is the last row. On three of the five bills that had nothing wrong (UCSF, MedStar, and a Cleveland Clinic new-patient statement), the arithmetic checks said a total or balance didn't add up. The causes, found after scoring:
- **UCSF and Cleveland Clinic:** the statement's overall total was taken as the last visit's total. On Cleveland Clinic, OCR also missed one $452.00 line.
- **MedStar:** underlined "Total" rows were read as charge lines. A payment-plan box listing other accounts was read as charges and payments.
- **Brown Health:** Itemize caught the real problem, a closing Totals row that leaves out the hospital visit. But it also read a $662.13 charge as a payment, because the guide's callout text "Payments" ran into its description. That produced a second, spurious mismatch.
- **The missed problem:** Brown's "payments received, not yet applied". Itemize noticed the $24.47 but decided the amount due already allowed for it.

Dates go wrong on statements that print a posting date beside each line (UCSF, Cleveland Clinic).

**What changed after this, and what didn't.** The parser was not changed after the test run. What changed is what the page says. Arithmetic findings now say that they depend on reading the layout right, that they misfired on 3 of 5 correct hospital sample bills, and that every highlighted line should be checked against the paper bill before disputing it. Duplicates, payments not taken off, stay dates and EOB comparisons don't depend on column totals and keep their plain wording.

These are guide brochures, not real patients' bills: callout numbers, side notes and "SAMPLE" watermarks sit on top of the statements. That makes them harder to read than a typical bill. There are also only 14 of them.

### Rights

All 12 worked examples in CMS's own No Surprises Act guides get the protection CMS says applies (`eval/run_rights.py`). I wrote the rules after reading those examples, so this shows the rules match CMS's reading. It is not a blind test.

## How it works

1. **Reading.** A PDF's own text is used when it carries the bill (pdfplumber). If the page is a picture, or the statement is printed at an angle, the page is rendered and read with **RapidOCR**, which runs PaddleOCR's PP-OCRv6 models on ONNX Runtime on CPU. Photos are shrunk in the browser first. Text runs at different angles are straightened separately. This covers a bill photographed on top of a letter, or a tilted sample pasted into a brochure.
2. **Layout.** Words become rows. The header row, even when it is stacked over two or three lines, gives each money column a role: charge, payment/adjustment, balance, insurance pending, patient share or ignore. Each amount goes to the nearest column.
3. **Parsing.** Rows become sections, items, printed totals and balances. The amount due is picked from weighted labels such as "total amount due", "balance due" and "you owe". Account summaries and payment coupons above the table are kept out of the line items.
4. **Checks** run on the parsed bill plus whatever you add: stay dates, the EOB amount and your answers.
5. **Rights and letters** come from fixed rules (`rights.py`, `assistance.py`, `letters.py`), each citing CMS, the statute or the IRS rule it comes from.

Bills are read in memory and never stored. The API takes JSON (text or a base64 file, 4 MB at most), is rate-limited per address, and sends a strict Content Security Policy.

## How it was built (commits)

| Commit | What |
|---|---|
| `910079e` | Evaluation frozen first: the real sample bills' answers, the synthetic generator with its answer hashes, and the CMS cases. |
| `0319934` | Reader, parser, checks, rights, letters and web page, frozen before the held-out runs. Dev results were 60/60 on synthetic dev (text and OCR) and 6/6 amounts due on real dev. |
| TODO_COMMIT | The held-out runs, scored once, plus the web page changes made after them. |

Changes made after looking at the dev sample bills:
- pages where the statement is printed at an angle are read with OCR
- straightening by text angle groups
- ignoring text left of the table's date column
- skipping summary boxes whose labels sit above their values
- reading "$167 94" as $167.94

Each fixed a dev document without breaking the synthetic dev set.

## Limitations

- **OCR misreads.** A blurry photo or a watermark can turn "-$34.06" into "834.06". Every result shows what was read, so check the highlighted lines against your paper bill.
- **Layouts it hasn't seen.** Statements vary a lot between hospitals, and the real test set is 8 documents.
- **No codes or prices.** Itemize doesn't judge whether a CPT/HCPCS code or a price is fair. CPT descriptions are licensed by the AMA and not used here.
- **Federal rules only.** Many states have stronger surprise-billing and financial assistance laws. Itemize says so, but doesn't apply them.
- **Not legal advice.** For help with a surprise bill, call the No Surprises Help Desk at 1-800-985-3059.

## Run it

```bash
pip install -e ".[dev,ocr]"
itemize bill.pdf --admitted 2026-09-14 --discharged 2026-09-17     # command line
uvicorn itemize.api:create_app --factory                           # web app on http://127.0.0.1:8000
pytest
```

To reproduce the evaluation:

```bash
python eval/synth.py --split dev        # and --split test
python eval/run_synth.py --split dev --path text      # or --path ocr
python eval/run_rights.py
# real sample bills: download the PDFs in data/real/manifest.json to data/raw/public/<id>.pdf
python eval/run_real.py --split dev
```

Deploy (AWS Lambda free tier): `bash scripts/build_lambda.sh && UPLOAD_VIA_S3=1 bash scripts/deploy_lambda.sh`. OpenCV and ONNX Runtime ship as an xz archive that a cold start unpacks to `/tmp`, which keeps the package under Lambda's 250 MB limit.

## Sources and licences

- **No Surprises Act**: 42 U.S.C. 300gg-131 (emergency), 300gg-132 (non-emergency) and 300gg-135 (air ambulance). CMS, *No Surprises Act: Overview of Key Consumer Protections* (rev. 06/2026), its decision tree and the consumer pages at [cms.gov/medical-bill-rights](https://www.cms.gov/medical-bill-rights).
- **Medicare itemized statement**: Social Security Act section 1806(b).
- **Financial assistance**: Internal Revenue Code section 501(r) and 26 CFR 1.501(r)-4 to -6. HHS 2026 Poverty Guidelines (Federal Register, January 15, 2026).
- **Sample statements** in the demo are made up. The real sample bills used for testing belong to the hospitals that publish them and are only linked.
- **RapidOCR** (Apache-2.0) and **PaddleOCR** PP-OCRv6 models (Apache-2.0). **pdfplumber** (MIT), **pypdfium2** (Apache-2.0 / BSD-3).
- **Public Sans** typeface: U.S. General Services Administration, SIL Open Font License.

Code: MIT.
