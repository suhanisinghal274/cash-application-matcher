-- Finance reporting queries over the cash-application run.
-- Each query starts with "-- name: <file>" and is exported to outputs/tableau/<file>.csv.
-- As-at date for ageing: 2026-12-01.

-- name: kpi_summary
-- Headline numbers for the run: lines and SGD value by decision.
SELECT decision,
       COUNT(*)                                   AS bank_lines,
       ROUND(SUM(amount_sgd), 2)                  AS value_sgd,
       ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM match_results), 1) AS pct_lines
FROM match_results
GROUP BY decision
ORDER BY value_sgd DESC;

-- name: daily_cash_applied
-- Cash received per value date, split by how it was handled.
SELECT value_date,
       ROUND(SUM(CASE WHEN decision = 'auto_applied' THEN amount_sgd ELSE 0 END), 2) AS auto_applied_sgd,
       ROUND(SUM(CASE WHEN decision = 'review'       THEN amount_sgd ELSE 0 END), 2) AS in_review_sgd,
       ROUND(SUM(CASE WHEN decision = 'exception'    THEN amount_sgd ELSE 0 END), 2) AS unapplied_sgd
FROM match_results
GROUP BY value_date
ORDER BY value_date;

-- name: match_rate_trend
-- Auto-match rate per value date, by line count and by value. The trend line for the dashboard.
SELECT value_date,
       COUNT(*)                                                                   AS bank_lines,
       ROUND(100.0 * SUM(decision = 'auto_applied') / COUNT(*), 1)                AS auto_match_pct_lines,
       ROUND(100.0 * SUM(CASE WHEN decision = 'auto_applied' THEN amount_sgd ELSE 0 END)
             / SUM(amount_sgd), 1)                                                AS auto_match_pct_value
FROM match_results
GROUP BY value_date
ORDER BY value_date;

-- name: audit_trail_sample
-- What an auditor would sample: every auto-posting with who, when and which control allowed it.
SELECT payment_id, value_date, amount, currency, invoices, ROUND(score, 3) AS score,
       decided_by, decided_at, approval_status, control_result
FROM match_results
WHERE decision = 'auto_applied'
ORDER BY RANDOM()
LIMIT 25;

-- name: unapplied_cash_ageing
-- Cash received but not yet applied (review + exception), aged from value date.
SELECT CASE
         WHEN julianday('2026-12-01') - julianday(value_date) <= 7  THEN '0-7 days'
         WHEN julianday('2026-12-01') - julianday(value_date) <= 14 THEN '8-14 days'
         ELSE '15-30 days'
       END                         AS age_bucket,
       decision,
       COUNT(*)                    AS bank_lines,
       ROUND(SUM(amount_sgd), 2)   AS value_sgd
FROM match_results
WHERE decision IN ('review', 'exception')
GROUP BY age_bucket, decision
ORDER BY age_bucket, decision;

-- name: exception_reasons
-- Why lines were sent to a person. This is the improvement backlog.
SELECT reason,
       decision,
       COUNT(*)                  AS bank_lines,
       ROUND(SUM(amount_sgd), 2) AS value_sgd
FROM match_results
WHERE decision <> 'auto_applied'
GROUP BY reason, decision
ORDER BY bank_lines DESC;

-- name: match_rate_by_customer
-- Auto-match rate for the 20 customers with the most bank lines.
-- Low rates point to customers worth asking for better remittance advice.
WITH applied AS (
  SELECT DISTINCT m.payment_id, i.customer_id
  FROM match_results m, json_each(m.invoices) j
  JOIN invoices i ON i.invoice_no = j.value
)
SELECT c.customer_id,
       c.customer_name,
       COUNT(*)                                                        AS bank_lines,
       ROUND(100.0 * SUM(m.decision = 'auto_applied') / COUNT(*), 1)   AS auto_match_pct
FROM match_results m
JOIN applied a   ON a.payment_id = m.payment_id
JOIN customers c ON c.customer_id = a.customer_id
GROUP BY c.customer_id, c.customer_name
ORDER BY bank_lines DESC
LIMIT 20;

-- name: deductions_taken
-- Short-payments on auto-applied lines, using the engine's own deduction type.
WITH lines AS (
  SELECT m.payment_id, m.deduction_type, m.amount, m.amount_sgd, SUM(i.amount) AS invoice_total
  FROM match_results m, json_each(m.invoices) j
  JOIN invoices i ON i.invoice_no = j.value
  WHERE m.decision = 'auto_applied'
  GROUP BY m.payment_id
)
SELECT deduction_type,
       COUNT(*)                              AS bank_lines,
       ROUND(SUM((invoice_total - amount) * amount_sgd / amount), 2) AS deduction_sgd
FROM lines
GROUP BY deduction_type;

-- name: unearned_discounts
-- Discounts taken outside the window and held for a person: how late, and how much revenue is at stake.
WITH lines AS (
  SELECT m.payment_id, m.value_date, m.amount, m.amount_sgd,
         SUM(i.amount) AS invoice_total, MIN(i.invoice_date) AS invoice_date, MAX(i.due_date) AS due_date
  FROM match_results m, json_each(m.invoices) j
  JOIN invoices i ON i.invoice_no = j.value
  WHERE m.deduction_type = 'unearned_discount' AND m.decision = 'review'
  GROUP BY m.payment_id
)
SELECT CASE
         WHEN value_date < invoice_date THEN 'dated before invoice'
         WHEN value_date <= due_date    THEN 'after window, before due date'
         ELSE 'after due date'
       END                                   AS timing,
       COUNT(*)                              AS bank_lines,
       ROUND(SUM((invoice_total - amount) * amount_sgd / amount), 2) AS discount_sgd
FROM lines
GROUP BY timing
ORDER BY bank_lines DESC;

-- name: ar_ageing_after_run
-- Open receivables after this run's auto-applications, aged by due date.
WITH cleared AS (
  SELECT DISTINCT j.value AS invoice_no
  FROM match_results m, json_each(m.invoices) j
  WHERE m.decision = 'auto_applied'
),
open_ar AS (
  SELECT i.*, i.amount * f.to_sgd AS amount_sgd
  FROM invoices i
  JOIN fx_rates f ON f.currency = i.currency
  WHERE i.status = 'open' AND i.invoice_no NOT IN (SELECT invoice_no FROM cleared)
)
SELECT CASE
         WHEN julianday('2026-12-01') - julianday(due_date) <= 0  THEN '1 Current'
         WHEN julianday('2026-12-01') - julianday(due_date) <= 30 THEN '2 1-30 overdue'
         WHEN julianday('2026-12-01') - julianday(due_date) <= 60 THEN '3 31-60 overdue'
         WHEN julianday('2026-12-01') - julianday(due_date) <= 90 THEN '4 61-90 overdue'
         ELSE '5 90+ overdue'
       END                         AS ageing_bucket,
       COUNT(*)                    AS invoices,
       ROUND(SUM(amount_sgd), 2)   AS open_sgd
FROM open_ar
GROUP BY ageing_bucket
ORDER BY ageing_bucket;

-- name: dso
-- Days sales outstanding (count-back simplification): open AR / last 90 days of billing * 90.
WITH cleared AS (
  SELECT DISTINCT j.value AS invoice_no
  FROM match_results m, json_each(m.invoices) j
  WHERE m.decision = 'auto_applied'
),
ar AS (
  SELECT SUM(i.amount * f.to_sgd) AS open_ar
  FROM invoices i JOIN fx_rates f ON f.currency = i.currency
  WHERE i.status = 'open' AND i.invoice_no NOT IN (SELECT invoice_no FROM cleared)
),
sales AS (
  SELECT SUM(i.amount * f.to_sgd) AS billed_90d
  FROM invoices i JOIN fx_rates f ON f.currency = i.currency
  WHERE julianday('2026-12-01') - julianday(i.invoice_date) BETWEEN 0 AND 90
)
SELECT ROUND(ar.open_ar, 2) AS open_ar_sgd,
       ROUND(sales.billed_90d, 2) AS billed_last_90d_sgd,
       ROUND(ar.open_ar / sales.billed_90d * 90, 1) AS dso_days
FROM ar, sales;
