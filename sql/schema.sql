-- Schema for the cash-application run (SQLite).
-- build_db.py creates these tables, then loads the CSVs into them.

CREATE TABLE customers (
    customer_id         TEXT PRIMARY KEY,
    customer_name       TEXT NOT NULL,
    currency            TEXT NOT NULL,          -- billing currency
    payment_terms_days  INTEGER NOT NULL,       -- 30 / 45 / 60
    country             TEXT
);

CREATE TABLE invoices (
    invoice_no    TEXT PRIMARY KEY,             -- INV-2026-nnnnnn
    customer_id   TEXT NOT NULL REFERENCES customers(customer_id),
    invoice_date  TEXT NOT NULL,                -- ISO date
    due_date      TEXT NOT NULL,
    currency      TEXT NOT NULL,
    amount        REAL NOT NULL CHECK (amount > 0),
    status        TEXT NOT NULL CHECK (status IN ('open', 'paid'))
);

CREATE TABLE bank_payments (
    payment_id       TEXT PRIMARY KEY,          -- one bank statement line
    value_date       TEXT NOT NULL,
    payer_name       TEXT,                      -- as printed by the bank
    currency         TEXT NOT NULL,
    amount           REAL NOT NULL,
    remittance_text  TEXT
);

CREATE TABLE fx_rates (
    currency  TEXT PRIMARY KEY,
    to_sgd    REAL NOT NULL
);

-- One row per bank line: the decision and its audit trail.
CREATE TABLE match_results (
    payment_id        TEXT PRIMARY KEY REFERENCES bank_payments(payment_id),
    decision          TEXT NOT NULL CHECK (decision IN ('auto_applied', 'review', 'exception')),
    invoices          TEXT NOT NULL,            -- JSON array of invoice_no applied or proposed
    score             REAL,                     -- model confidence for the top candidate
    reason            TEXT,                     -- why it was posted, or why a person must look
    suggestions       TEXT,                     -- JSON: top-3 candidates shown to the reviewer
    deduction_type    TEXT,                     -- none / bank_charges / early_payment_discount / unearned_discount / ...
    value_date        TEXT,
    payer_name        TEXT,
    currency          TEXT,
    amount            REAL,
    remittance_text   TEXT,
    split             TEXT,                     -- train / val / test
    amount_sgd        REAL,
    decided_at        TEXT NOT NULL,            -- audit: when
    decided_by        TEXT NOT NULL,            -- audit: engine version + threshold, or the analyst queue
    approval_status   TEXT NOT NULL,            -- audit: auto-posted under policy / awaiting approval
    control_result    TEXT                      -- audit: which control passed or blocked it
);

CREATE INDEX idx_invoices_customer ON invoices(customer_id, status);
CREATE INDEX idx_match_decision ON match_results(decision);
