"""Train the match scorer, pick the auto-apply threshold, and score three layers on held-out payments.

Layers compared (all on the same test payments):
  rules        exact invoice reference + exact amount, the classic first-pass rule
  rules_plus   adds typo repair, customer identification and fee/discount tolerance (still no ML)
  ml_only      candidate generation + learned scorer + the same hard controls
  ml           (final engine) ml_only, plus auto-apply where the rules_plus pick and the model agree

Outputs land in outputs/: metrics.json, match_results.csv, review_queue.csv and Tableau-ready extracts.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from .matcher import FEATURES, Matcher, build_proposals, classify_deduction, controls_pass

DATA, OUT = Path("data"), Path("outputs")
TARGET_PRECISION = 0.995          # a wrong auto-application costs far more than a manual one
FX_TO_SGD = {"SGD": 1.0, "USD": 1.34, "AUD": 0.88, "JPY": 0.0091, "INR": 0.016}
# Handling-time assumptions (minutes per bank line). Stated openly, change them to your own.
MIN_MANUAL, MIN_REVIEW, MIN_EXCEPTION = 4.0, 1.5, 8.0


def split(payments: pd.DataFrame, seed: int = 0) -> dict[str, str]:
    rng = np.random.default_rng(seed)
    r = rng.random(len(payments))
    return dict(zip(payments.payment_id, np.where(r < 0.6, "train", np.where(r < 0.8, "val", "test"))))


RULE_CONFIRM = 0.5   # model score needed to confirm a candidate the deterministic rule already picked


def decide(props: pd.DataFrame, payments: pd.DataFrame, threshold: float, review_floor: float = 0.05,
           rule_pick: dict | None = None) -> pd.DataFrame:
    """Turn scored proposals into one decision per payment: auto_applied / review / exception.
    With rule_pick (payment -> invoices chosen by the deterministic rule), a candidate is also
    auto-applied when the rule and the model agree and the model score is at least RULE_CONFIRM."""
    best = props.sort_values("score", ascending=False).groupby("payment_id", sort=False)
    out, used = [], set()
    for pay in payments.itertuples(index=False):
        if pay.payment_id not in best.groups:
            out.append({"payment_id": pay.payment_id, "decision": "exception", "invoices": "[]",
                        "score": 0.0, "reason": "no candidate invoices found (unapplied cash)", "deduction_type": None})
            continue
        g = best.get_group(pay.payment_id)
        top = g.iloc[0]
        ok, why = controls_pass(top)
        invs = json.loads(top.invoices)
        agreed = rule_pick is not None and rule_pick.get(pay.payment_id) == sorted(invs) and top.score >= RULE_CONFIRM
        if ok and (top.score >= threshold or agreed) and not (set(invs) & used):
            used.update(invs)
            decision = "auto_applied"
            reason = "model confident, controls passed" if top.score >= threshold else "rule and model agree, controls passed"
        elif top.score >= review_floor:
            decision = "review"
            reason = why if not ok else ("invoice already applied in this run" if set(invs) & used
                                         else "match below auto-apply confidence")
        else:
            decision, reason = "exception", "no confident candidate (unapplied cash)"
        sugg = [{"invoices": json.loads(r.invoices), "score": round(float(r.score), 3)} for r in g.head(3).itertuples()]
        out.append({"payment_id": pay.payment_id, "decision": decision, "invoices": top.invoices,
                    "score": float(top.score), "reason": reason, "suggestions": json.dumps(sugg),
                    "deduction_type": top.deduction_type})
    return pd.DataFrame(out)


def rules_layer(matcher: Matcher, payments: pd.DataFrame, plus: bool) -> pd.DataFrame:
    out = []
    for pay in payments.itertuples(index=False):
        if plus:
            exact, repaired, _ = matcher.resolve_refs(pay.remittance_text, float(pay.amount))
        else:
            exact, repaired = matcher.extract_refs(pay.remittance_text)
        refs = exact + (repaired if plus else [])
        decision, invs = "manual", []
        if refs:
            rows = matcher.inv.loc[refs]
            total = float(rows.amount.sum())
            diff = total - float(pay.amount)
            same = (rows.status == "open").all() and (rows.currency == pay.currency).all() and rows.customer_id.nunique() == 1
            if plus:
                text = (pay.remittance_text or "").lower()
                tol_ok = classify_deduction(total, float(pay.amount), pay.remittance_text, rows.invoice_date,
                                            pay.value_date) in ("none", "bank_charges", "early_payment_discount")
                policy = any(w in text for w in ["partial", "instal", "part payment", "dispute", "withheld", "damaged", "short paid"])
                ok = same and tol_ok and not policy
            else:
                ok = same and abs(diff) <= 0.01
            if ok:
                decision, invs = "auto_applied", sorted(refs)
        out.append({"payment_id": pay.payment_id, "decision": decision, "invoices": json.dumps(invs)})
    return pd.DataFrame(out)


def score_layer(dec: pd.DataFrame, truth: pd.DataFrame, payments: pd.DataFrame) -> dict:
    d = dec.merge(truth, on="payment_id").merge(payments[["payment_id", "amount", "currency"]], on="payment_id")
    d["sgd"] = d.amount * d.currency.map(FX_TO_SGD)
    auto = d[d.decision == "auto_applied"]
    correct = auto.apply(lambda r: json.loads(r.invoices) == json.loads(r.true_invoices)
                         and r.expected_handling == "apply", axis=1)
    n = len(d)
    review = (d.decision == "review").sum()
    exc = (d.decision.isin(["exception", "manual"])).sum()
    minutes_before = n * MIN_MANUAL
    minutes_after = review * MIN_REVIEW + exc * (MIN_MANUAL if "manual" in set(d.decision) else MIN_EXCEPTION)
    applicable = (d.expected_handling == "apply").sum()
    return {
        "payments": int(n),
        "auto_recall": round(float(correct.sum()) / applicable, 4) if applicable else 0.0,
        "auto_match_rate": round(len(auto) / n, 4),
        "auto_match_rate_by_value": round(auto.sgd.sum() / d.sgd.sum(), 4),
        "auto_precision": round(float(correct.mean()) if len(auto) else 1.0, 4),
        "misapplications": int((~correct).sum()) if len(auto) else 0,
        "review_rate": round(review / n, 4),
        "exception_or_manual_rate": round(exc / n, 4),
        "est_hours_saved_per_1000_lines": round((minutes_before - minutes_after) / 60 / n * 1000, 1),
    }


ENGINE_VERSION = "cash-app-engine 1.1"   # 1.1: discounts must be inside the discount window


def add_audit_fields(dec: pd.DataFrame, threshold: float) -> pd.DataFrame:
    """Who decided, when, under which rule, and what still needs approval.
    The engine proposes; only policy-compliant matches post without a person (segregation of duties)."""
    run_at = pd.Timestamp.now(tz="Asia/Singapore").isoformat(timespec="seconds")
    auto = dec.decision == "auto_applied"
    dec["decided_at"] = run_at
    dec["decided_by"] = np.where(auto, f"{ENGINE_VERSION} (threshold {threshold})", "pending: AR analyst")
    dec["approval_status"] = np.where(auto, "auto-posted under policy", "awaiting analyst approval")
    dec["control_result"] = dec.reason
    return dec


def main() -> None:
    OUT.mkdir(exist_ok=True)
    customers = pd.read_csv(DATA / "customers.csv")
    invoices = pd.read_csv(DATA / "invoices.csv")
    payments = pd.read_csv(DATA / "bank_payments.csv").fillna({"remittance_text": ""})
    truth = pd.read_csv(DATA / "ground_truth.csv")
    matcher = Matcher(customers, invoices)

    print("building candidate matches ...")
    props = build_proposals(matcher, payments, truth)
    parts = split(payments)
    props["split"] = props.payment_id.map(parts)
    payments["split"] = payments.payment_id.map(parts)

    tr = props[props.split == "train"]
    model = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.08, random_state=0)
    model.fit(tr[FEATURES], tr.label)
    props["score"] = model.predict_proba(props[FEATURES])[:, 1]

    # Pick the lowest threshold that keeps auto-application precision >= target on validation.
    rp = rules_layer(matcher, payments, plus=True)
    rule_pick = {r.payment_id: json.loads(r.invoices) for r in rp.itertuples() if r.decision == "auto_applied"}
    val_pay, val_props = payments[payments.split == "val"], props[props.split == "val"]
    threshold = 0.99
    for t in np.round(np.arange(0.10, 0.995, 0.01), 2):
        m = score_layer(decide(val_props, val_pay, t, rule_pick=rule_pick), truth, val_pay)
        if m["auto_precision"] >= TARGET_PRECISION:
            threshold = float(t)
            break
    print(f"auto-apply threshold chosen on validation: {threshold}")

    test_pay, test_props = payments[payments.split == "test"], props[props.split == "test"]
    results = {
        "rules": score_layer(rules_layer(matcher, test_pay, plus=False), truth, test_pay),
        "rules_plus": score_layer(rules_layer(matcher, test_pay, plus=True), truth, test_pay),
        "ml_only": score_layer(decide(test_props, test_pay, threshold), truth, test_pay),
        "ml": score_layer(decide(test_props, test_pay, threshold, rule_pick=rule_pick), truth, test_pay),
    }
    # Rules-plus precision on validation too, so a lucky test split can't flatter it.
    results["rules_plus_validation_precision"] = score_layer(rules_layer(matcher, val_pay, plus=True), truth, val_pay)["auto_precision"]

    # Where does the truth sit among the suggestions shown to a reviewer?
    dec_test = decide(test_props, test_pay, threshold, rule_pick=rule_pick).merge(truth, on="payment_id")
    rq = dec_test[dec_test.decision == "review"]
    top1 = rq.apply(lambda r: json.loads(r.suggestions)[0]["invoices"] == json.loads(r.true_invoices), axis=1)
    top3 = rq.apply(lambda r: any(s["invoices"] == json.loads(r.true_invoices) for s in json.loads(r.suggestions)), axis=1)
    has_truth = rq.true_invoices != "[]"
    results["review_queue"] = {
        "items": int(len(rq)),
        "top1_suggestion_correct": round(float(top1[has_truth].mean()), 4) if has_truth.any() else None,
        "top3_contains_correct": round(float(top3[has_truth].mean()), 4) if has_truth.any() else None,
    }
    results["by_scenario_ml"] = (dec_test.groupby("scenario").decision.value_counts(normalize=True)
                                 .unstack(fill_value=0).round(3).to_dict(orient="index"))
    results["threshold"] = threshold
    results["assumptions"] = {"minutes_manual": MIN_MANUAL, "minutes_review": MIN_REVIEW,
                              "minutes_exception": MIN_EXCEPTION, "target_precision": TARGET_PRECISION}
    (OUT / "metrics.json").write_text(json.dumps(results, indent=2))

    # Full-run outputs for the dashboard, SQL and Tableau (every payment, labelled by split).
    all_dec = decide(props, payments, threshold, rule_pick=rule_pick).merge(payments, on="payment_id").merge(
        truth[["payment_id", "scenario", "true_invoices", "deduction_reason"]], on="payment_id")
    all_dec["amount_sgd"] = (all_dec.amount * all_dec.currency.map(FX_TO_SGD)).round(2)
    all_dec = add_audit_fields(all_dec, threshold)
    all_dec.to_csv(OUT / "match_results.csv", index=False)
    all_dec[all_dec.decision == "review"].to_csv(OUT / "review_queue.csv", index=False)
    props.drop(columns=["label"]).to_csv(OUT / "proposals_scored.csv", index=False)

    print(json.dumps({k: v for k, v in results.items() if k != "by_scenario_ml"}, indent=2))


if __name__ == "__main__":
    main()
