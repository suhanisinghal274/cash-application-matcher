# Apple's cash cycle barely moved in FY2026. Its component stock grew fivefold.

**Suhani Singhal** | December 2026 | [Interactive Tableau dashboard](https://public.tableau.com/app/profile/suhani.singhal7578/viz/AppleFY2026InventoryBuild/Dashboard1) | Source: Apple SEC filings and Q4 FY2026 earnings call

**The point.** Apple's cash conversion cycle went from −71 to −67 days in FY2026, which looks like a quiet year. Underneath, inventory rose from $5.7bn to $14.5bn, the highest quarter-end figure in the SEC's structured data (back to 2008). If inventory days had stayed at the FY2025 level, Apple would hold about **$8.2bn** less stock.

![Inventory by quarter, and what moved the cash cycle](chart.png)

## What changed
- **It is parts, not unsold products.** Components went from $2.1bn to $10.4bn. Finished goods rose only from $3.6bn to $4.1bn.
- **It is recent.** Inventory was still $6.7bn in March. It reached $11.1bn in June and $14.5bn in September.
- **The headline hid it.** Inventory added 12.2 days to the cycle, but payable days rose 7.0 and receivable days fell 1.5. Parts bought on credit raise inventory and payables together, so part of that offset may be the same purchases, not better supplier terms.

## Most likely explanation: securing scarce parts as memory prices rise
Apple does not explain the increase, so this is my inference.

| Evidence | What it suggests |
|---|---|
| The 10-K reports supply constraints and rising costs for advanced chips, memory and storage, and expects memory and storage to get worse. | A reason to hold more |
| Manufacturing purchase commitments rose from $57.0bn in June to $89.7bn in September. The part due after 12 months went from $0.8bn to $7.0bn. | Buying further ahead |
| On the call, CEO John Ternus said "carry-in inventory" is helping to offset memory costs, and that this benefit will shrink. | Stock bought earlier is protecting margin |

**Higher prices alone are unlikely to explain it.** Components grew 4.9 times. Even if average part costs had doubled, Apple would still hold about 2.5 times the volume. **A normal product launch is unlikely too:** the previous four September quarter-ends were between $4.9bn and $7.3bn.

## Why it matters
- **Margin:** Apple uses first-in, first-out costing, so older, cheaper parts reach cost of sales first. As they run out, margins feel current prices. Apple guides to a 45-46% gross margin next quarter, against 47.9% last quarter, mainly because of memory.
- **Risk:** if demand or part prices fall, Apple could face write-downs or cancellation fees.

## What I would monitor each quarter
1. **Components and finished goods separately.** Rising finished goods would point to weak demand, a different problem.
2. **Inventory days next to purchase commitments.** Both rising means the build is continuing.
3. **Inventory days on their own,** not only the cash cycle, which can net off large moves.

## What the filings do not say
Which parts are held, how much of the rise is price or volume, and whether the build was deliberate. No analyst on the call asked about the inventory balance. With internal data I would first split the increase by part, price and quantity.

---
*Method: days use year-end balances and 365 days. Payables cover all suppliers. Commitments are typed in from filing text; everything else is rebuilt by `build_data.py`. Researched and drafted with AI assistance (Claude). Not investment advice.*

*Sources: [FY2026 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm) · [Q3 FY2026 10-Q](https://www.sec.gov/Archives/edgar/data/320193/000032019326000020/aapl-20260627.htm) · [FY2025 10-K](https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20250927.htm) · [Q4 FY2026 call transcript](https://www.fool.com/earnings/call-transcripts/2026/11/02/apple-aapl-q4-2026-earnings-call-transcript/)*
