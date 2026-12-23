"""Cash-application matching engine.

For every bank payment line:
  1. Identify the customer from the (messy) bank payer name.
  2. Read invoice references out of the remittance text, repairing simple typos.
  3. Propose candidate applications: referenced invoices, single invoices with a
     matching amount, and combinations of open invoices that sum to the payment.
  4. Score each candidate with a model trained on past, already-reconciled payments.
  5. Apply controls. Only a confident candidate that passes every control is
     auto-applied; everything else goes to a person.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache

import numpy as np
import pandas as pd

BANK_NOISE = ["TRF FR ", " SG BR"]
LEGAL_SUFFIXES = r"\b(PTE|PTY|LTD|LIMITED|SDN|BHD|CO|INC|LLC)\b"
DEDUCTION_WORDS = ["less", "chg", "charge", "fee", "disc", "deduct", "net of", "short"]
POLICY_REVIEW_WORDS = ["partial", "instal", "part payment", "dispute", "disputed", "withheld",
                       "damaged", "credit note", "short paid"]
BANK_FEE_MAX = 50.0          # small wire fees are written off automatically
DISCOUNT_RATE = 0.02         # 2% early-payment discount ...
DISCOUNT_DAYS = 10           # ... earned only if paid within 10 days of the invoice date ("2/10")
DISCOUNT_WORDS = ["disc", "2/10"]
FEE_WORDS = ["fee", "chg", "charge"]


def classify_deduction(total: float, paid: float, text: str, invoice_dates, value_date) -> str:
    """Name the short-payment under policy. The single definition used by the rules, the controls and the SQL.

    Returns none | bank_charges | early_payment_discount | unearned_discount | overpayment | unexplained.
    Discounts are tested before fees: 2% of a small invoice is under the fee limit, so testing fees
    first would let a late discount through as a bank charge.
    """
    diff, text = total - paid, (text or "").lower()
    if abs(diff) <= 0.01:
        return "none"
    if diff < 0:
        return "overpayment"
    is_2pct = abs(diff / total - DISCOUNT_RATE) < 0.001
    says_discount = any(w in text for w in DISCOUNT_WORDS)
    says_fee = any(w in text for w in FEE_WORDS)
    if says_discount or (is_2pct and not says_fee):
        if not is_2pct:
            return "unexplained"            # claims a discount, but not at the agreed rate
        paid_on = pd.Timestamp(value_date)
        ages = [(paid_on - pd.Timestamp(d)).days for d in invoice_dates]
        return "early_payment_discount" if all(0 <= a <= DISCOUNT_DAYS for a in ages) else "unearned_discount"
    return "bank_charges" if diff <= BANK_FEE_MAX else "unexplained"


def norm_name(s: str) -> str:
    s = s.upper()
    for n in BANK_NOISE:
        s = s.replace(n, " ")
    s = re.sub(LEGAL_SUFFIXES, " ", s)
    return re.sub(r"[^A-Z0-9]", "", s)


@dataclass
class Proposal:
    payment_id: str
    invoices: tuple[str, ...]
    source: str                      # ref | ref_plus | amount | subset
    features: dict = field(default_factory=dict)
    score: float = 0.0


class Matcher:
    def __init__(self, customers: pd.DataFrame, invoices: pd.DataFrame):
        self.customers = customers.set_index("customer_id")
        self.inv = invoices.set_index("invoice_no")
        self.inv_digits = {no.split("-")[-1]: no for no in self.inv.index}
        self.cust_norm = {cid: norm_name(n) for cid, n in self.customers.customer_name.items()}
        open_inv = invoices[invoices.status == "open"]
        self.open_by_cust = {cid: g.sort_values("amount", ascending=False)[["invoice_no", "amount"]]
                             .itertuples(index=False, name=None) for cid, g in open_inv.groupby("customer_id")}
        self.open_by_cust = {k: list(v) for k, v in self.open_by_cust.items()}

    # ---- 1. customer identification -------------------------------------------------
    @lru_cache(maxsize=None)
    def identify_customer(self, payer: str) -> tuple[tuple[str, float], ...]:
        p = norm_name(payer)
        if len(p) < 4:
            return ()
        scores = []
        for cid, cn in self.cust_norm.items():
            s = SequenceMatcher(None, p, cn).ratio()
            if len(p) >= 8 and (cn.startswith(p) or p.startswith(cn)):
                s = max(s, 0.95)
            scores.append((cid, s))
        scores.sort(key=lambda x: -x[1])
        return tuple(scores[:3])

    # ---- 2. reference extraction ----------------------------------------------------
    def extract_refs(self, text: str) -> tuple[list[str], list[str]]:
        """Return (exact invoice numbers, repaired invoice numbers)."""
        exact, repaired = [], []
        for m in re.finditer(r"(P\.?O\.?\s*#?\s*)?(\d+)", text or "", flags=re.I):
            if m.group(1):          # purchase-order numbers are not invoice references
                continue
            run = m.group(2)
            if len(run) == 10 and run.startswith("2026"):
                run = run[4:]
            if len(run) != 6:
                continue
            if run in self.inv_digits:
                exact.append(self.inv_digits[run])
            else:
                fix = self._repair(run)
                if fix:
                    repaired.append(fix)
        return sorted(set(exact)), sorted(set(repaired) - set(exact))

    def _repair(self, d: str) -> str | None:
        """One substituted digit or one swapped pair; only accept a unique open invoice."""
        cands = self._neighbours(d)
        return cands.pop() if len(cands) == 1 else None

    def _neighbours(self, d: str) -> set[str]:
        cands = set()
        for i in range(len(d)):
            for c in "0123456789":
                if c != d[i]:
                    v = d[:i] + c + d[i + 1:]
                    if v in self.inv_digits:
                        cands.add(self.inv_digits[v])
            if i < len(d) - 1:
                v = d[:i] + d[i + 1] + d[i] + d[i + 2:]
                if v in self.inv_digits:
                    cands.add(self.inv_digits[v])
        return cands

    def resolve_refs(self, text: str, amount: float) -> tuple[list[str], list[str], int]:
        """Like extract_refs, but a quoted invoice whose amount doesn't fit is checked for a typo:
        if exactly one open invoice one digit away matches the amount, use that instead.
        Returns (exact refs kept, repaired refs, number of quoted refs replaced as typos)."""
        exact, repaired = self.extract_refs(text)
        if len(exact) != 1:
            return exact, repaired, 0
        q = exact[0]
        tol = self._tolerance(amount)
        if abs(float(self.inv.at[q, "amount"]) - amount) <= tol:
            return exact, repaired, 0
        fits = [n for n in self._neighbours(q.split("-")[-1])
                if self.inv.at[n, "status"] == "open" and abs(float(self.inv.at[n, "amount"]) - amount) <= tol]
        if len(fits) == 1:
            # Only trust the repair if the amount itself is unambiguous for this customer:
            # with a price list, several open invoices can share the same amount.
            cid = self.inv.at[fits[0], "customer_id"]
            same_amount = sum(abs(a - amount) <= tol for _, a in self.open_by_cust.get(cid, []))
            if same_amount == 1:
                return [], sorted(set(repaired) | {fits[0]}), 1
        return exact, repaired, 0

    # ---- 3. candidate proposals ------------------------------------------------------
    @staticmethod
    def _tolerance(amount: float) -> float:
        return max(BANK_FEE_MAX, amount * (DISCOUNT_RATE + 0.005))

    def _subsets(self, cid: str, target: float, exclude: set[str], max_k: int = 5, limit: int = 15):
        items = [(n, a) for n, a in self.open_by_cust.get(cid, []) if n not in exclude and a <= target + 1][:40]
        tol = self._tolerance(target)
        out: list[tuple[str, ...]] = []

        def dfs(start, chosen, total):
            if len(out) >= limit:
                return
            if len(chosen) >= 2 and abs(target - total) <= tol and total >= target - tol:
                out.append(tuple(chosen))
            if len(chosen) == max_k:
                return
            for i in range(start, len(items)):
                n, a = items[i]
                if total + a > target + tol:
                    continue
                dfs(i + 1, chosen + [n], total + a)

        dfs(0, [], 0.0)
        return out

    def propose(self, pay: pd.Series) -> list[Proposal]:
        pid, amt = pay.payment_id, float(pay.amount)
        exact, repaired, replaced = self.resolve_refs(pay.remittance_text, amt)
        cust_cands = self.identify_customer(pay.payer_name)
        cust_ids = [c for c, s in cust_cands if s >= 0.75]
        for n in exact + repaired:
            cid = self.inv.at[n, "customer_id"]
            if cid not in cust_ids:
                cust_ids.append(cid)

        seen: set[tuple[str, ...]] = set()
        props: list[Proposal] = []

        def add(invs, source):
            key = tuple(sorted(invs))
            if key and key not in seen:
                seen.add(key)
                props.append(Proposal(pid, key, source))

        refs = exact + repaired
        if refs:
            add(refs, "ref")
            for r in refs:
                if len(refs) > 1:
                    add([r], "ref")
            ref_sum = float(self.inv.loc[refs, "amount"].sum())
            gap = amt - ref_sum
            if gap > BANK_FEE_MAX:  # payment covers more than the referenced invoices
                cid = self.inv.at[refs[0], "customer_id"]
                for n, a in self.open_by_cust.get(cid, []):
                    if n not in refs and abs(a - gap) <= self._tolerance(gap):
                        add(refs + [n], "ref_plus")
        for cid in cust_ids[:3]:
            tol = self._tolerance(amt)
            for n, a in self.open_by_cust.get(cid, []):
                if abs(a - amt) <= tol:
                    add([n], "amount")
        for cid in cust_ids[:2]:
            for combo in self._subsets(cid, amt, exclude=set()):
                add(list(combo), "subset")

        for p in props:
            p.features = self._features(pay, p, exact, repaired, cust_cands, len(props), replaced)
        return props

    # ---- 4. features -----------------------------------------------------------------
    def _features(self, pay, p: Proposal, exact, repaired, cust_cands, n_props, replaced=0) -> dict:
        rows = self.inv.loc[list(p.invoices)]
        total = float(rows.amount.sum())
        amt = float(pay.amount)
        diff = amt - total
        text = (pay.remittance_text or "").lower()
        cust_score = dict(cust_cands)
        prop_cust = rows.customer_id.iloc[0]
        top_score = cust_cands[0][1] if cust_cands else 0.0
        second = cust_cands[1][1] if len(cust_cands) > 1 else 0.0
        due = pd.to_datetime(rows.due_date)
        return {
            "n_invoices": len(p.invoices),
            "ref_exact_frac": sum(i in exact for i in p.invoices) / len(p.invoices),
            "ref_repaired_frac": sum(i in repaired for i in p.invoices) / len(p.invoices),
            "refs_found": len(exact) + len(repaired),
            "typo_replaced": replaced,
            "refs_not_covered": len(set(exact + repaired) - set(p.invoices)),
            "abs_diff": abs(diff),
            "diff_pct": diff / total if total else 0.0,
            "exact_amount": float(abs(diff) <= 0.01),
            "fee_like": float(0 < -diff <= BANK_FEE_MAX),
            "discount_like": float(abs(-diff / total - DISCOUNT_RATE) < 0.001) if total else 0.0,
            "mentions_deduction": float(any(w in text for w in DEDUCTION_WORDS)),
            "mentions_policy_review": float(any(w in text for w in POLICY_REVIEW_WORDS)),
            "cust_score": cust_score.get(prop_cust, 0.0),
            "cust_is_top": float(bool(cust_cands) and cust_cands[0][0] == prop_cust),
            "cust_margin": top_score - second,
            "multi_customer": float(rows.customer_id.nunique() > 1),
            "currency_match": float((rows.currency == pay.currency).all()),
            "all_open": float((rows.status == "open").all()),
            "days_past_due": float((pd.Timestamp(pay.value_date) - due).dt.days.mean()),
            "n_competing": n_props,
            "src_ref": float(p.source == "ref"),
            "src_ref_plus": float(p.source == "ref_plus"),
            "src_amount": float(p.source == "amount"),
            "src_subset": float(p.source == "subset"),
            # Used by the controls only. Not in FEATURES, so the model never sees it.
            "deduction_type": classify_deduction(total, amt, pay.remittance_text, rows.invoice_date, pay.value_date),
        }


FEATURES = ["n_invoices", "ref_exact_frac", "ref_repaired_frac", "refs_found", "typo_replaced", "refs_not_covered",
            "abs_diff", "diff_pct", "exact_amount", "fee_like", "discount_like", "mentions_deduction",
            "mentions_policy_review", "cust_score", "cust_is_top", "cust_margin", "multi_customer",
            "currency_match", "all_open", "days_past_due", "n_competing", "src_ref", "src_ref_plus",
            "src_amount", "src_subset"]


def build_proposals(matcher: Matcher, payments: pd.DataFrame, truth: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per (payment, candidate application). Label = candidate equals ground truth."""
    tmap = {} if truth is None else {r.payment_id: tuple(json.loads(r.true_invoices)) for r in truth.itertuples()}
    rows = []
    for pay in payments.itertuples(index=False):
        s = pd.Series(pay._asdict())
        for p in matcher.propose(s):
            r = {"payment_id": p.payment_id, "invoices": json.dumps(list(p.invoices)), "source": p.source, **p.features}
            if truth is not None:
                r["label"] = int(tuple(sorted(tmap.get(p.payment_id, ()))) == p.invoices)
            rows.append(r)
    return pd.DataFrame(rows)


def controls_pass(f: pd.Series) -> tuple[bool, str]:
    """Hard rules an auto-application must pass, whatever the model says."""
    if f.all_open < 1:
        return False, "invoice already settled (possible duplicate payment)"
    if f.currency_match < 1:
        return False, "currency mismatch"
    if f.multi_customer > 0:
        return False, "invoices from more than one customer"
    if f.mentions_policy_review > 0:
        return False, "partial payment or dispute: needs a person"
    if f.refs_not_covered > 0:
        return False, "remittance quotes an invoice that is not in this match"
    if f.diff_pct > 0.0001:
        return False, "overpayment: needs a person"
    if f.deduction_type == "unearned_discount":
        return False, f"2% discount taken outside the {DISCOUNT_DAYS}-day window"
    if f.deduction_type not in ("none", "bank_charges", "early_payment_discount"):
        return False, "unexplained short payment"
    return True, "ok"
