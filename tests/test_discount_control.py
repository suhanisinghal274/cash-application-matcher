"""The 2% discount is earned only within 10 days of the invoice date."""
import json

import pandas as pd
import pytest

from cashapp.evaluate import rules_layer
from cashapp.matcher import Matcher, build_proposals, classify_deduction, controls_pass

INV_DATE = "2026-10-01"


def kind(total, paid, text, value_date, dates=(INV_DATE,)):
    return classify_deduction(total, paid, text, dates, value_date)


@pytest.mark.parametrize("value_date, expected", [
    ("2026-10-01", "early_payment_discount"),   # same day
    ("2026-10-11", "early_payment_discount"),   # day 10, last day of the window
    ("2026-10-12", "unearned_discount"),        # day 11
    ("2026-12-15", "unearned_discount"),        # long overdue
    ("2026-09-30", "unearned_discount"),        # dated before the invoice exists
])
def test_window_boundaries(value_date, expected):
    assert kind(10_000, 9_800, "INV less 2% disc", value_date) == expected


def test_small_late_discount_is_not_a_bank_fee():
    # 2% of 1,000 is 20, under the 50 fee limit
    assert kind(1_000, 980, "INV less 2% disc", "2026-12-15") == "unearned_discount"
    assert kind(1_000, 980, "INV", "2026-12-15") == "unearned_discount"


def test_stated_bank_fee_that_happens_to_be_2pct_stays_a_fee():
    assert kind(1_000, 980, "INV less bank chgs", "2026-12-15") == "bank_charges"


def test_one_old_invoice_makes_the_discount_unearned():
    assert kind(10_000, 9_800, "2% disc", "2026-10-11", ("2026-10-05", "2026-09-01")) == "unearned_discount"


@pytest.mark.parametrize("paid, text, expected", [
    (1_000, "INV", "none"), (1_010, "INV", "overpayment"),
    (900, "INV", "unexplained"), (970, "INV less disc", "unexplained"), (975, "INV", "bank_charges"),
])
def test_other_short_payments(paid, text, expected):
    assert kind(1_000, paid, text, "2026-10-05") == expected


@pytest.mark.parametrize("amount, value_date, posts", [
    (9_800.0, "2026-10-08", True), (9_800.0, "2026-11-20", False),
])
def test_rules_and_controls_agree(amount, value_date, posts):
    customers = pd.DataFrame([{"customer_id": "C0001", "customer_name": "Orchid Retail Pte Ltd"}])
    invoices = pd.DataFrame([{"invoice_no": "INV-2026-100000", "customer_id": "C0001", "invoice_date": INV_DATE,
                              "due_date": "2026-10-31", "currency": "SGD", "amount": 10_000.0, "status": "open"}])
    pay = pd.DataFrame([{"payment_id": "P1", "value_date": value_date, "payer_name": "ORCHID RETAIL", "currency": "SGD",
                         "amount": amount, "remittance_text": "INV-2026-100000 less 2% disc"}])
    m = Matcher(customers, invoices)
    prop = build_proposals(m, pay).iloc[0]
    assert json.loads(prop.invoices) == ["INV-2026-100000"]
    ok, why = controls_pass(prop)
    assert ok is posts
    assert posts or "10-day window" in why
    assert (rules_layer(m, pay, plus=True).iloc[0].decision == "auto_applied") is posts
