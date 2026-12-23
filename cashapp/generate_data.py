"""Generate a synthetic order-to-cash dataset: customers, invoices and bank payment lines.

Every payment carries ground truth (which invoices it really pays and why the
amount may differ), so the matcher can be scored the way a controller would:
how much cash was applied automatically, and how often an automatic
application was wrong.

No real company or customer data is used.
"""
from __future__ import annotations

import argparse
import json
import random
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from .matcher import DISCOUNT_DAYS

PREFIXES = ["Lumen", "Harbour", "Orchid", "Meridian", "Straits", "Kestrel", "Banyan", "Nimbus",
            "Pinnacle", "Sapphire", "Tanjong", "Raffles", "Coral", "Summit", "Vertex", "Jade",
            "Monsoon", "Lotus", "Equator", "Halcyon", "Aurora", "Cobalt", "Granite", "Marina"]
MIDDLES = ["Retail", "Telecom", "Electronics", "Distribution", "Education", "Systems", "Trading",
           "Mobile", "Digital", "Solutions", "Enterprise", "Networks", "Logistics", "Media"]
SUFFIXES = ["Pte Ltd", "Pty Ltd", "Ltd", "Inc", "Sdn Bhd", "Co., Ltd", "LLC"]
CURRENCIES = {"SGD": 0.40, "USD": 0.30, "AUD": 0.15, "JPY": 0.05, "INR": 0.10}
TERMS = [30, 45, 60]

# Payment scenarios and how often each happens. The mix is meant to look like a
# shared-service cash-application queue, not a clean textbook case.
SCENARIOS = {
    "exact_single": 0.37,       # one invoice, exact amount, clean reference
    "multi_invoice": 0.14,      # one payment covering 2-5 invoices
    "bank_charges": 0.09,       # short-paid by a small bank/wire fee
    "early_discount": 0.05,     # 2% early-payment discount taken
    "no_reference": 0.10,       # exact amount, no invoice number in remittance
    "typo_reference": 0.08,     # invoice number mistyped by the customer
    "partial_payment": 0.04,    # instalment against one invoice
    "dispute_short_pay": 0.03,  # customer withholds part of an invoice
    "unidentified": 0.04,       # payer not recognisable, no reference
    "duplicate_payment": 0.03,  # pays an invoice that is already settled
    "wrong_reference": 0.03,    # quotes a different open invoice than the one it pays
}


def _company_name(rng: random.Random, used: set[str]) -> str:
    while True:
        name = f"{rng.choice(PREFIXES)} {rng.choice(MIDDLES)} {rng.choice(SUFFIXES)}"
        if name not in used:
            used.add(name)
            return name


def _bank_payer_name(rng: random.Random, legal_name: str) -> str:
    """How the customer's name shows up on a bank statement: upper case, cut short, mangled."""
    base = legal_name.upper().replace(",", "").replace(".", "")
    variants = [
        base,
        base.replace(" PTE LTD", "").replace(" PTY LTD", "").replace(" SDN BHD", ""),
        base[:18],
        base.replace(" ", "")[:16],
        "TRF FR " + base[:20],
        base + " SG BR",
    ]
    return rng.choice(variants)


def _format_ref(rng: random.Random, inv_no: str) -> str:
    """Customers write the same invoice number many ways."""
    digits = inv_no.split("-")[-1]
    year = inv_no.split("-")[1]
    return rng.choice([
        inv_no, inv_no.replace("-", ""), f"inv {year}-{digits}", f"Invoice {digits}",
        f"INV{digits}", f"#{digits}", inv_no.lower(),
    ])


def _typo(rng: random.Random, inv_no: str) -> str:
    digits = list(inv_no.split("-")[-1])
    i = rng.randrange(len(digits))
    if rng.random() < 0.5 and i < len(digits) - 1:   # swap two adjacent digits
        digits[i], digits[i + 1] = digits[i + 1], digits[i]
        if digits[i] == digits[i + 1]:
            digits[i] = str((int(digits[i]) + 1) % 10)
    else:                                             # replace one digit
        digits[i] = str((int(digits[i]) + rng.randint(1, 9)) % 10)
    return "INV-" + inv_no.split("-")[1] + "-" + "".join(digits)


def generate(n_customers: int = 300, n_invoices: int = 7000, n_payments: int = 4000,
             seed: int = 7, out_dir: Path = Path("data")) -> None:
    rng = random.Random(seed)
    nprng = np.random.default_rng(seed)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Customers
    used: set[str] = set()
    cur_names, cur_p = list(CURRENCIES), list(CURRENCIES.values())
    customers = []
    for i in range(n_customers):
        customers.append({
            "customer_id": f"C{i + 1:04d}",
            "customer_name": _company_name(rng, used),
            "currency": nprng.choice(cur_names, p=cur_p),
            "payment_terms_days": rng.choice(TERMS),
            "country": rng.choice(["SG", "SG", "AU", "MY", "IN", "JP", "HK"]),
        })
    # Sister entities: same brand, different legal entity and country. Bank names collide.
    for i in rng.sample(range(n_customers), 30):
        base = customers[i]["customer_name"].rsplit(" ", 2 if customers[i]["customer_name"].endswith(("Pte Ltd", "Pty Ltd", "Sdn Bhd", "Co., Ltd")) else 1)[0]
        sib = f"{base} {rng.choice([x for x in SUFFIXES if not customers[i]['customer_name'].endswith(x)])}"
        if sib in used:
            continue
        used.add(sib)
        customers.append({"customer_id": f"C{len(customers) + 1:04d}", "customer_name": sib,
                          "currency": nprng.choice(cur_names, p=cur_p),
                          "payment_terms_days": rng.choice(TERMS), "country": rng.choice(["SG", "AU", "MY", "IN"])})
    n_customers = len(customers)
    cust_df = pd.DataFrame(customers)
    # About a quarter of customers buy from a fixed price list, so the same amount recurs.
    price_list = {c["customer_id"]: [round(float(nprng.lognormal(8.0, 0.8)), 2) for _ in range(3)]
                  for c in customers if rng.random() < 0.25}

    # Invoices: a few big customers produce most invoices (Pareto-like).
    weights = nprng.pareto(1.2, n_customers) + 1
    weights /= weights.sum()
    start = date(2026, 6, 1)
    invoices = []
    for j in range(n_invoices):
        c = customers[nprng.choice(n_customers, p=weights)]
        inv_date = start + timedelta(days=int(nprng.integers(0, 180)))
        fx = {"SGD": 1, "USD": 0.75, "AUD": 1.15, "JPY": 110, "INR": 62}[c["currency"]]
        raw = rng.choice(price_list[c["customer_id"]]) if c["customer_id"] in price_list else float(nprng.lognormal(mean=8.3, sigma=1.1))
        amount = round(raw * fx, 0 if c["currency"] == "JPY" else 2)
        invoices.append({
            "invoice_no": f"INV-2026-{100000 + j:06d}",
            "customer_id": c["customer_id"],
            "invoice_date": inv_date.isoformat(),
            "due_date": (inv_date + timedelta(days=c["payment_terms_days"])).isoformat(),
            "currency": c["currency"],
            "amount": max(amount, 50.0),
            "status": "open",
        })
    inv_df = pd.DataFrame(invoices)

    # Mark ~15% of invoices as already settled (needed for duplicate-payment cases).
    paid_idx = nprng.choice(n_invoices, size=int(n_invoices * 0.15), replace=False)
    inv_df.loc[paid_idx, "status"] = "paid"

    open_by_cust = {cid: g.index.tolist() for cid, g in inv_df[inv_df.status == "open"].groupby("customer_id")}
    paid_list = inv_df.index[inv_df.status == "paid"].tolist()
    consumed: set[int] = set()   # an open invoice is paid at most once in the batch

    def take_open(k: int) -> list[int] | None:
        cands = [cid for cid, idxs in open_by_cust.items()
                 if len([x for x in idxs if x not in consumed]) >= k]
        if not cands:
            return None
        cid = rng.choice(cands)
        free = [x for x in open_by_cust[cid] if x not in consumed]
        picked = rng.sample(free, k)
        consumed.update(picked)
        return picked

    scen_names, scen_p = list(SCENARIOS), list(SCENARIOS.values())
    payments, truth = [], []
    for p in range(n_payments):
        scen = str(nprng.choice(scen_names, p=scen_p))
        k = rng.randint(2, 5) if scen == "multi_invoice" else 1
        if scen == "duplicate_payment":
            idxs = [rng.choice(paid_list)]
        else:
            idxs = take_open(k)
            if idxs is None:
                break
        rows = inv_df.loc[idxs]
        cust = cust_df.set_index("customer_id").loc[rows.iloc[0].customer_id]
        total = float(rows.amount.sum())
        refs = [_format_ref(rng, n) for n in rows.invoice_no]
        payer = _bank_payer_name(rng, cust.customer_name)
        deduction_reason, amount = "none", total
        remit = "PAYMENT " + " ".join(refs)

        if scen == "multi_invoice":
            shown = refs if rng.random() < 0.7 else refs[: max(1, len(refs) - 1)]   # sometimes one ref missing
            remit = rng.choice(["Settlement of ", "PMT ", "Invoices: ", ""]) + ", ".join(shown)
        elif scen == "bank_charges":
            fee = rng.choice([10, 15, 20, 25, 30, 35])
            amount = total - fee
            deduction_reason = "bank_charges"
            remit = f"{refs[0]} " + rng.choice(["less bank chgs", "net of charges", "OUR fees deducted", ""])
        elif scen == "early_discount":
            amount = round(total * 0.98, 2)
            deduction_reason = "early_payment_discount"
            remit = f"{refs[0]} " + rng.choice(["less 2% disc", "2/10 net 30 discount taken", "early pay disc"])
        elif scen == "no_reference":
            remit = rng.choice(["PAYMENT", "SUPPLIER PAYMENT", "GIRO", "TT REMITTANCE", ""])
        elif scen == "typo_reference":
            remit = "PAYMENT " + _typo(rng, rows.iloc[0].invoice_no)
        elif scen == "partial_payment":
            amount = round(total * rng.choice([0.25, 0.4, 0.5]), 2)
            deduction_reason = "partial_payment"
            remit = f"{refs[0]} " + rng.choice(["instalment 1", "part payment", "partial settlement"])
        elif scen == "dispute_short_pay":
            amount = round(total * rng.uniform(0.6, 0.9), 2)
            deduction_reason = "dispute"
            remit = f"{refs[0]} " + rng.choice(["short paid - damaged units", "withheld pending credit note",
                                                "disputed qty", "pricing dispute"])
        elif scen == "unidentified":
            payer = rng.choice(["GLOBAL HOLDINGS 88", "MR TAN WEI MING", "ACCT 0012-3345", "OVERSEAS REMIT",
                                "FAST PAYMENT", "PARENT CO TREASURY"])
            remit = rng.choice(["PAYMENT", "", "REMIT", "TRADE PAYMENT"])
        elif scen == "duplicate_payment":
            remit = "PAYMENT " + refs[0]
        elif scen == "wrong_reference":
            # quotes another open invoice of the same customer whose amount clearly differs
            other = [x for x in open_by_cust.get(rows.iloc[0].customer_id, []) if x not in idxs
                     and abs(inv_df.at[x, "amount"] - total) > max(50, 0.03 * total)]
            remit = "PAYMENT " + (_format_ref(rng, inv_df.at[rng.choice(other), "invoice_no"]) if other else "")

        # Purchase-order numbers look a lot like invoice numbers.
        if rng.random() < 0.10:
            remit += f" PO {rng.randint(100000, 106999)}"

        value_date = (date(2026, 11, 1) + timedelta(days=int(nprng.integers(0, 30)))).isoformat()
        pay_id = f"P{p + 1:05d}"
        payments.append({
            "payment_id": pay_id, "value_date": value_date, "payer_name": payer,
            "currency": cust.currency, "amount": round(amount, 0 if cust.currency == "JPY" else 2),
            "remittance_text": remit.strip(),
        })
        # Ground truth: what a careful accountant would do with this line.
        expected = "apply" if scen not in ("unidentified", "duplicate_payment", "partial_payment",
                                           "dispute_short_pay", "wrong_reference") else "review"
        # A discount is earned only inside the 2/10 window. Taken late, it is a short payment to query.
        if scen == "early_discount":
            age = (date.fromisoformat(value_date) - date.fromisoformat(rows.iloc[0].invoice_date)).days
            if not 0 <= age <= DISCOUNT_DAYS:
                expected = "review"
        truth.append({
            "payment_id": pay_id, "scenario": scen,
            "true_invoices": json.dumps(sorted(rows.invoice_no.tolist())) if scen != "duplicate_payment" else "[]",
            "true_customer_id": rows.iloc[0].customer_id, "deduction_reason": deduction_reason,
            "expected_handling": expected,
        })

    pay_df, truth_df = pd.DataFrame(payments), pd.DataFrame(truth)
    cust_df.to_csv(out_dir / "customers.csv", index=False)
    inv_df.to_csv(out_dir / "invoices.csv", index=False)
    pay_df.to_csv(out_dir / "bank_payments.csv", index=False)
    truth_df.to_csv(out_dir / "ground_truth.csv", index=False)
    print(f"customers={len(cust_df)} invoices={len(inv_df)} payments={len(pay_df)}")
    print(truth_df.scenario.value_counts().to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--payments", type=int, default=4000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", type=Path, default=Path("data"))
    a = ap.parse_args()
    generate(n_payments=a.payments, seed=a.seed, out_dir=a.out)
