# Finance operations primer: the processes this project touches

Short notes on the shared-service processes behind cash application, written while building this project.
They are general descriptions, not any specific company's procedures.

## The three big shared-service processes

| Process | Starts with | Ends with | Typical pain points |
|---|---|---|---|
| **Procure-to-pay (P2P)** | Purchase requisition | Supplier paid, AP cleared | Invoice capture, 3-way match exceptions (PO / goods receipt / invoice), duplicate payments, payment-run timing |
| **Order-to-cash (O2C)** | Customer order | Cash applied, AR cleared | Credit checks, invoicing errors, **cash application**, deductions and disputes, collections, DSO |
| **Record-to-report (R2R)** | Transactions posted | Financial statements | Accruals, reconciliations, intercompany, close calendar pressure, variance commentary |

## Order-to-cash, step by step

1. **Order and credit check.** Is the customer allowed to buy on credit, and how much?
2. **Invoice.** Raised from the order or delivery. In Singapore, GST-registered businesses are moving to sending invoice data to IRAS through InvoiceNow (Peppol), phased in up to April 2031.
3. **Receivable (AR).** The invoice sits in the AR sub-ledger as open until paid.
4. **Payment arrives.** A bank statement line (MT940 / camt.053 / bank portal file) with an amount, payer name and free-text remittance.
5. **Cash application.** Match the bank line to open invoices and clear them. *This project.*
6. **Deductions and disputes.** Short-payments are coded (bank fee, discount, dispute, partial) and routed: small fees written off within policy, disputes to the account owner.
7. **Collections and dunning.** Overdue invoices chased in ageing order.
8. **Reconciliation.** AR sub-ledger reconciled to the general ledger; unapplied cash and suspense accounts cleared at month-end.

## Cash application vocabulary

- **Remittance advice:** the customer's note of what a payment covers. Often missing, partial or wrong.
- **Hit rate / auto-match rate:** share of bank lines (or value) applied without a person.
- **Unapplied cash:** received but not yet matched. It overstates AR and DSO until cleared.
- **On-account cash:** applied to the customer but not to a specific invoice.
- **Short-pay:** paid less than the invoice. Needs a deduction reason code.
- **Write-off tolerance:** small differences (for example bank fees under a fixed amount) cleared without approval.
- **Misapplication:** cash applied to the wrong invoice or customer. Worse than leaving it unapplied, because it corrupts the customer's balance, collections and possibly revenue reporting.

## Key metrics

- **DSO (days sales outstanding)** = receivables / revenue × days. How long customers take to pay.
- **DPO (days payables outstanding)** = payables / cost of goods sold × days. How long you take to pay suppliers.
- **DIO (days inventory outstanding)** = inventory / COGS × days.
- **Cash conversion cycle** = DSO + DIO − DPO. Negative means suppliers fund working capital (see `analysis/` for Apple's figures from its 10-K filings).
- **AR ageing:** open invoices bucketed by days past due (current, 1–30, 31–60, 61–90, 90+).

## Controls (why the matcher is built the way it is)

- **Segregation of duties:** the person or system that proposes an entry should not be the only one approving it. Here the model proposes, rules gate it, and a person approves anything uncertain.
- **Audit trail:** every application records what matched, the score, the rule that allowed it, and who or what approved it.
- **Tolerances are policy, not model output.** Fee and discount limits are fixed in code and owned by finance.
- **Precision before coverage.** A wrong automatic posting costs more than a manual one, so the auto-apply threshold is set by a precision target (99.5%), not by maximising the match rate.
- **Confidential data stays inside.** Any AI call on real customer data needs the company's approved, governed setup. This project uses only synthetic data.

## Month-end close, in one paragraph

Sub-ledgers (AR, AP, fixed assets) are closed and reconciled to the general ledger; accruals and
prepayments are booked; intercompany balances are agreed; unapplied cash and suspense accounts are
cleared or explained; then results are reviewed against forecast and prior period, with commentary on
material variances. Faster cash application shortens the close because fewer items sit unexplained.
