# Cash Application Matcher

[![Tests](https://github.com/suhanisinghal274/cash-application-matcher/actions/workflows/ci.yml/badge.svg)](https://github.com/suhanisinghal274/cash-application-matcher/actions/workflows/ci.yml)

**Matching incoming bank payments to open invoices, automatically where it's safe, and with a person where it isn't.**

> **Also here:** a one-page memo, [Apple's cash cycle barely moved in FY2026. Its component stock grew fivefold.](analysis/apple-inventory-memo/README.md) and its [Tableau dashboard](https://public.tableau.com/app/profile/suhani.singhal7578/viz/AppleFY2026InventoryBuild/Dashboard1).

On {{ml.payments}} held-out payment lines of synthetic order-to-cash data:

| | Exact-reference rule | + typo repair, customer ID, fee tolerance | ML scoring + controls | **Final: ML, or rule and ML agree** |
|---|---|---|---|---|
| Lines auto-applied | {{rules.auto_match_rate}} | {{rules_plus.auto_match_rate}} | {{ml_only.auto_match_rate}} | **{{ml.auto_match_rate}}** |
| Value auto-applied | {{rules.auto_match_rate_by_value}} | {{rules_plus.auto_match_rate_by_value}} | {{ml_only.auto_match_rate_by_value}} | **{{ml.auto_match_rate_by_value}}** |
| Precision of auto-applications | {{rules.auto_precision}} | {{rules_plus.auto_precision}} | {{ml_only.auto_precision}} | **{{ml.auto_precision}}** |
| Recall (auto-applicable lines that were auto-applied) | {{rules.auto_recall}} | {{rules_plus.auto_recall}} | {{ml_only.auto_recall}} | **{{ml.auto_recall}}** |
| Wrong auto-applications | {{rules.misapplications}} | {{rules_plus.misapplications}} | {{ml_only.misapplications}} | **{{ml.misapplications}}** |
| Sent to review (with suggestions) | – | – | {{ml_only.review_rate}} | {{ml.review_rate}} |
| Left for full manual work | {{rules.exception_or_manual_rate}} | {{rules_plus.exception_or_manual_rate}} | {{ml_only.exception_or_manual_rate}} | {{ml.exception_or_manual_rate}} |
| Analyst hours saved per 1,000 lines* | {{rules.est_hours_saved_per_1000_lines}} | {{rules_plus.est_hours_saved_per_1000_lines}} | {{ml_only.est_hours_saved_per_1000_lines}} | **{{ml.est_hours_saved_per_1000_lines}}** |

Zero wrong postings in {{ml.auto_count}} held-out automatic applications doesn't prove the error rate is zero. By the
"rule of three", it puts a 95% upper bound of about 3/{{ml.auto_count}} on it, so read the precision as **at least ~{{ml.precision_lower_95}}**.
The final engine applies the deterministic rule's pick only when the model also scores it at least 0.5, and anything else
only above the model threshold. Compared with the exact-reference rule, it leaves {{ml.exception_or_manual_rate}} of lines for full
manual work instead of {{rules.exception_or_manual_rate}}, and gives a reviewer a ranked suggestion for most of the rest.

\*Assumes 4 minutes to apply a line by hand, 1.5 minutes to approve a suggested match, 8 minutes to research an exception. Change them in `cashapp/evaluate.py`.

In the review queue, the engine's top suggestion is correct {{review_queue.top1_suggestion_correct}} of the time,
and the right match is in its top three {{review_queue.top3_contains_correct}} of the time.

![Dashboard](docs/dashboard.png)

## A control failure, found and fixed (v1.1)

Version 1.0 reported 64.4% auto-applied with zero wrong postings in 513. **That zero was wrong, because the answer key was
wrong in the same way as the engine.** Both accepted any 2% deduction as an early-payment discount without checking when
the customer paid. Under "2/10" terms the discount is earned only within 10 days of the invoice date.

| Held-out lines | v1.0, original key | v1.0, corrected key | v1.1, corrected key |
|---|---|---|---|
| Lines auto-applied | 64.4% | 64.4% | {{ml.auto_match_rate}} |
| Wrong auto-applications | 0 of 513 | **27 of 513** | {{ml.misapplications}} of {{ml.auto_count}} |
| Precision (target 99.5%) | 100.00% | **94.74%** | {{ml.auto_precision}} |

Across the full 4,000 lines, 167 of 178 discounts were unearned: 156 paid after day 10 and 11 dated before their invoice.

- **Control:** a discount posts automatically only if every invoice is 0-10 days old on the value date. Otherwise a person decides.
- **The less obvious leak:** 2% of a small invoice is under the 50 bank-fee limit, so a late discount could still have posted
  as a "fee". Discounts are now tested before fees, and the SQL report uses the same definition instead of its own.
- **Tests:** `tests/test_discount_control.py` covers day 10 and day 11, small invoices, mixed-age invoices and real bank fees.

The match itself (which invoice was paid) was right in all 27 cases. What was wrong was giving away the 2% without anyone deciding to.

**The cost:** coverage falls by 30 lines, not 27. Three genuine bank fees came to about 2% with no wording to say so,
so they now go to a person too.

## Design decisions

**Why cash application.** I was studying system design and financial payment workflows, and the blog posts I read on them
gave me the reason to build this. It is high-volume, rule-heavy work where the last stretch still needs judgement.
Mistakes reach the customer's balance, so automation needs controls as well as accuracy.

**Precision before coverage.** A missed match costs a few minutes of review. A wrong one misstates the customer's open
invoices and can send a reminder to someone who has paid. So the target is 99.5% precision, and coverage is whatever that
allows. Even 99.5% permits 5 errors per 1,000 automatic postings, so a real team should set it from its own error costs.

**Treat a perfect score as a warning.** I noticed the discount error behind version 1.0's zero wrong postings: the answer
key and the engine shared the same mistake. Correcting the key revealed 27 wrong postings in 513, and the fix cost 3.8
points of coverage. Test labels need checking against policy, independently of the engine.

**AI suggests, rules decide, people approve.** The model ranks matches, but fixed rules can block any posting. Claude only
comments on items in the review queue. Disputes and partial payments always go to a person, because they are commercial decisions.

**What real data would change.** I would start in shadow mode, comparing the engine's picks with the team's actual postings.
Then I would add discount terms per customer, fee limits per currency, and separate results by customer and payment type,
since an average can hide one failing group.

## The business problem

A finance shared-service centre receives thousands of customer payments a month. Each one has to be
matched to the invoices it pays so they can be cleared from accounts receivable. The hard part is the
remittance information:

- one payment covers several invoices, and one of the numbers is missing;
- the invoice number is mistyped, or a purchase-order number looks like an invoice number;
- the customer deducts a bank fee or a 2% early-payment discount;
- the payer name on the bank statement is cut off, or is a sister company;
- the same amount recurs every month, so amount alone is ambiguous;
- the customer pays an invoice that was already paid.

Unapplied cash overstates receivables and DSO, delays collections and slows the month-end close.
A **wrong** application is worse: it corrupts a customer's balance and can trigger wrong dunning letters.
So the design goal is **precision first, then coverage**.

## Where this sits in order-to-cash

```mermaid
flowchart LR
    A[Customer order<br/>& credit check] --> B[Invoice issued<br/>AR open item]
    B --> C[Customer pays<br/>bank statement line<br/>+ remittance advice]
    C --> D{{"<b>Cash-application matcher</b><br/>(this project)"}}
    D -- confident + controls pass --> E[Post: clear invoice<br/>Dr Cash / Cr AR]
    D -- uncertain --> F[Analyst reviews<br/>suggested match]
    D -- no match --> G[Unapplied cash<br/>research / contact customer]
    F -- approves --> E
    G -- resolved --> E
    E --> H[Collections work only<br/>truly overdue items]
    E --> I[Month-end: AR sub-ledger<br/>reconciled to general ledger]
    style D fill:#dbe8fb,stroke:#2E6FD8
    style F fill:#fdf1d8,stroke:#D98E04
    style G fill:#eeeeee,stroke:#999
```

A person approves every amber or grey path. Only the blue engine's confident, policy-compliant matches post on their own.

## How it works

```mermaid
flowchart LR
    A[Bank statement line] --> B[Identify customer<br/>fuzzy payer-name match]
    A --> C[Read references<br/>regex + typo repair]
    B --> D[Generate candidates<br/>referenced invoices<br/>single amount match<br/>invoice combinations]
    C --> D
    D --> E[ML scorer<br/>gradient boosting on<br/>25 match features]
    E --> F{Controls pass AND<br/>score ≥ threshold, or<br/>rule and model agree?}
    F -- yes --> G[Auto-apply<br/>audit trail logged]
    F -- no, candidate exists --> H[Review queue<br/>top-3 suggestions<br/>+ Claude explanation]
    F -- no candidate --> I[Exception<br/>unapplied cash]
    H --> J[Analyst approves]
```

1. **Customer identification.** Bank payer names are normalised (legal suffixes, "TRF FR", truncation) and fuzzy-matched to the customer master.
2. **Reference extraction.** Invoice numbers in any format (`INV-2026-101234`, `inv 2026-101234`, `#101234`), plus repair of one mistyped or swapped digit when only one real invoice fits.
3. **Candidate matches.** Referenced invoices; referenced invoices plus the one the customer forgot to quote; single open invoices with a matching amount; combinations of up to five open invoices that sum to the payment.
4. **Scoring.** A gradient-boosted classifier, trained on past reconciled payments, scores each candidate on 25 features: reference evidence, amount difference, fee or discount pattern, customer-name similarity, ambiguity, currency, invoice status.
5. **Controls (fixed rules, not model output).** Auto-apply only if every invoice is still open, currencies match, all invoices belong to one customer, the remittance cites no other invoice, there is no partial-payment or dispute wording, and any difference is an exact match, a bank fee ≤ 50, or a 2% discount taken within 10 days of the invoice date.
6. **Threshold set by precision.** Auto-apply when the model score clears a threshold, or when the deterministic reference rule and the model pick the same invoices (model score ≥ 0.5). On a validation split, the lowest threshold that keeps auto-application precision ≥ 99.5% is chosen ({{threshold}}).
7. **Review assistant (optional, Claude).** For each review item, Claude reads the remittance and the candidates and returns a recommended match, a deduction reason code, an action and a two-sentence explanation. Code checks that the recommended candidate exists. **Claude never posts anything. A person approves.**

## Controls and audit trail

| Risk | Control |
|---|---|
| Applying cash to the wrong invoice | Precision-based threshold; ambiguous items go to review |
| Paying an already-settled invoice twice | Settled-invoice check sends it to exception as a possible duplicate |
| Writing off too much | Fee tolerance (≤ 50) and discount rate (2%) are fixed policy in code |
| Giving away discounts that were not earned | 2% accepted only 0-10 days after the invoice date; later ones go to review |
| Disputes and partial payments | Always held for a person, whatever the score |
| AI making things up | Claude only chooses among engine candidates; ids are validated; it can't post |
| Confidential data | Synthetic data only. Real use would need the company's approved AI environment |

**Segregation of duties.** The engine *proposes*; it doesn't own policy. Fee and discount tolerances, the precision target
and the "disputes go to a person" rule are set by finance and fixed in code. Anything outside policy needs an
analyst's approval, and the analyst can't change the tolerances. In production, the person who maintains the engine
would also be separate from the person who approves its threshold changes.

**Audit trail.** Every decision in `outputs/match_results.csv` (and the `match_results` table) records:

| Field | Meaning |
|---|---|
| `invoices`, `score` | what was matched and how confident the model was |
| `decision`, `reason`, `control_result` | auto-applied / review / exception, and which control allowed or blocked it |
| `deduction_type` | none, bank charge, earned discount, unearned discount or unexplained |
| `decided_by` | engine version and threshold, or the analyst queue it is waiting in |
| `decided_at` | timestamp of the run |
| `approval_status` | auto-posted under policy, or awaiting analyst approval |
| `suggestions` | the top three candidates shown to the reviewer |

`sql/queries.sql → audit_trail_sample` pulls a random sample of auto-postings the way an auditor would.

## Finance reporting (SQL)

`sql/schema.sql` defines the tables (customers, invoices, bank payments, FX rates, match results with audit fields). `sql/queries.sql` runs on the SQLite database built from the run and exports Tableau-ready CSVs to `outputs/tableau/`:

- KPI summary by decision (lines and SGD value)
- Daily cash received: auto-applied vs in review vs unapplied
- Auto-match rate trend by day (lines and value)
- Audit-trail sample of auto-postings
- Unapplied cash ageing
- Exception reasons (the improvement backlog)
- Auto-match rate by customer (who to ask for better remittance advice)
- Deductions taken (bank fees, discounts)
- Unearned discounts held for review, by how late they were
- AR ageing after the run, and DSO

## Context: why this matters at Apple's scale

`analysis/apple_working_capital.py` pulls Apple's public 10-K data from SEC and computes working-capital days.
In FY2026 Apple's cash conversion cycle was about **−67 days** (DSO ≈ 33, DIO ≈ 22, DPO ≈ 122). Each day of DSO
is roughly **USD 1.3 bn** of cash, so accurate, fast cash application matters at this scale.

## Run it

```powershell
pip install -r requirements.txt
python -m cashapp.generate_data      # synthetic customers, invoices, bank lines, ground truth
python -m cashapp.evaluate           # train, choose threshold, score three layers  (~5 min)
python -m cashapp.build_db           # SQLite + finance queries + Tableau extracts
python -m cashapp.make_figures      # summary image + LinkedIn carousel PDF
streamlit run app/streamlit_app.py   # interactive dashboard
python -m pytest tests               # control tests (pip install pytest)
```

Optional Claude review assistant (`ant auth login`, or set `ANTHROPIC_API_KEY`):

```powershell
python -m cashapp.review_assistant --dry-run     # see the exact prompt, no API call
python -m cashapp.review_assistant --limit 60    # run on 60 held-out review items
```

## Limits, stated honestly

- **Synthetic data.** Scenario mix and messiness are my assumptions. Real remittances also arrive as PDFs, emails and lockbox files.
- **Discount terms are assumed.** The data has no discount terms per customer, so one 2/10 policy applies to everyone.
- **The fee limit ignores currency.** It is 50 units of any currency, so it is far tighter for JPY than for USD.
- **Some generated payments predate their invoice.** The generator picks the two dates independently.
- **Single batch.** Real cash application runs daily against a changing open-items list, with customer-specific learning over time.
- **Time savings are estimates** from stated handling times, not measurements.
- **The next steps** would be: shadow mode alongside a real team, customer-specific alias and deduction learning, reading remittance PDFs, and duplicate-payment detection across days.

Built with Claude (Anthropic) as an AI pair-programmer.

## Repository

```
cashapp/generate_data.py     synthetic order-to-cash data with ground truth
cashapp/matcher.py           customer ID, reference repair, candidates, features, controls
cashapp/evaluate.py          training, precision-based threshold, layer comparison, outputs
cashapp/review_assistant.py  optional Claude reviewer's assistant
cashapp/build_db.py          SQLite load and Tableau exports
sql/queries.sql              finance reporting queries
app/streamlit_app.py         dashboard
tests/                       discount-control tests
analysis/                    Apple working capital from SEC 10-K data
analysis/apple-inventory-memo/  memo on the FY2026 inventory build, with data and script
docs/finance-ops-primer.md   O2C / P2P / R2R notes, metrics, controls
```
