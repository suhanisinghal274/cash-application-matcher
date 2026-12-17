"""Claude as a reviewer's assistant for the cash-application review queue.

Claude never posts anything. For each payment a person has to review, it reads the
remittance text and the candidate matches the engine found, then returns a
recommendation, a deduction reason code and a short explanation. Code checks
that the recommended candidate really exists before it is shown to anyone.

Usage:
    python -m cashapp.review_assistant --dry-run          # print one prompt, no API call
    python -m cashapp.review_assistant --limit 60         # run on 60 test-set review items
Credentials: `ant auth login`, or set ANTHROPIC_API_KEY.
Model: claude-opus-5-5 by default; override with CLAUDE_MODEL.
"""
from __future__ import annotations

import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

DATA, OUT = Path("data"), Path("outputs")
CACHE = OUT / "ai_suggestions.jsonl"
MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")

SYSTEM = """You assist an accounts-receivable analyst in a finance shared-service centre.
A bank payment could not be applied automatically. You see the bank line, the customer's
remittance text, and up to five candidate invoice matches found by the matching engine.

Recommend the candidate the evidence supports, or "none" if no candidate is supported.
Use only the data given. Do not invent invoice numbers or amounts.
Classify why the paid amount differs from the invoice total, if it does.
Policy: partial payments and disputes are always held for a person to agree with the customer;
a payment against an already settled invoice is a possible duplicate and must be investigated.
Keep the explanation to two sentences a controller could read in ten seconds, citing the evidence."""

SCHEMA = {
    "type": "object",
    "properties": {
        "recommended_candidate": {"type": "string", "description": "Candidate id such as C1, or none"},
        "deduction_reason": {"type": "string", "enum": ["none", "bank_charges", "early_payment_discount",
                                                        "partial_payment", "dispute", "overpayment", "unknown"]},
        "recommended_action": {"type": "string", "enum": ["apply", "apply_with_deduction", "hold_for_customer_query",
                                                          "investigate_possible_duplicate", "put_on_account"]},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "explanation": {"type": "string"},
    },
    "required": ["recommended_candidate", "deduction_reason", "recommended_action", "confidence", "explanation"],
    "additionalProperties": False,
}


def build_prompt(item: pd.Series, props: pd.DataFrame, invoices: pd.DataFrame, customers: pd.DataFrame) -> tuple[str, dict]:
    cand = props[props.payment_id == item.payment_id].sort_values("score", ascending=False).head(5)
    names = customers.set_index("customer_id").customer_name
    lines, ids = [], {}
    for k, r in enumerate(cand.itertuples(), start=1):
        cid = f"C{k}"
        invs = json.loads(r.invoices)
        ids[cid] = invs
        rows = invoices.loc[invs]
        detail = "; ".join(f"{n} ({names[x.customer_id]}, {x.currency} {x.amount:,.2f}, due {x.due_date}, {x.status})"
                           for n, x in rows.iterrows())
        lines.append(f"{cid}: total {rows.amount.sum():,.2f} | engine score {r.score:.2f} | {detail}")
    prompt = (f"Bank line {item.payment_id}: {item.currency} {item.amount:,.2f} on {item.value_date}\n"
              f"Payer name on statement: {item.payer_name}\n"
              f"Remittance text: \"{item.remittance_text}\"\n"
              f"Engine's reason for review: {item.reason}\n\nCandidates:\n" + ("\n".join(lines) or "(none found)"))
    return prompt, ids


def ask_claude(client, prompt: str) -> dict:
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=2000,
        system=SYSTEM,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",   # if the request is declined, the API retries it on a fallback model
        messages=[{"role": "user", "content": prompt}],
    )
    if resp.stop_reason == "refusal":
        return {"error": "refused"}
    text = next((b.text for b in resp.content if b.type == "text"), "{}")
    return json.loads(text)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()

    invoices = pd.read_csv(DATA / "invoices.csv").set_index("invoice_no")
    customers = pd.read_csv(DATA / "customers.csv")
    truth = pd.read_csv(DATA / "ground_truth.csv")
    props = pd.read_csv(OUT / "proposals_scored.csv")
    queue = pd.read_csv(OUT / "review_queue.csv").fillna({"remittance_text": ""})
    queue = queue[queue.payment_id.isin(props[props.split == "test"].payment_id)].head(a.limit)

    if a.dry_run:
        prompt, _ = build_prompt(queue.iloc[0], props, invoices, customers)
        print("SYSTEM:\n" + SYSTEM + "\n\nUSER:\n" + prompt)
        return

    import anthropic  # imported here so the rest of the project runs without the SDK
    client = anthropic.Anthropic()
    done = {}
    if CACHE.exists():
        done = {json.loads(l)["payment_id"]: json.loads(l) for l in CACHE.read_text().splitlines() if l.strip()}

    def work(item):
        if item.payment_id in done:
            return done[item.payment_id]
        prompt, ids = build_prompt(item, props, invoices, customers)
        try:
            ans = ask_claude(client, prompt)
        except anthropic.APIError as e:   # keep going; the item stays with the reviewer
            ans = {"error": type(e).__name__}
        rec = ans.get("recommended_candidate", "none")
        ans["recommended_invoices"] = ids.get(rec, []) if rec in ids else []
        ans["valid_candidate"] = rec == "none" or rec in ids     # guard against made-up ids
        ans["payment_id"] = item.payment_id
        return ans

    with ThreadPoolExecutor(a.workers) as ex:
        results = list(ex.map(work, [r for _, r in queue.iterrows()]))
    CACHE.write_text("\n".join(json.dumps(r) for r in results) + "\n")

    df = pd.DataFrame(results).rename(columns={"deduction_reason": "ai_deduction_reason"}).merge(truth, on="payment_id")
    ok = df[df["error"].isna()] if "error" in df else df
    has_inv = ok.true_invoices != "[]"
    inv_acc = ok[has_inv].apply(lambda r: sorted(r.recommended_invoices) == json.loads(r.true_invoices), axis=1).mean()
    none_acc = (ok[~has_inv].recommended_candidate == "none").mean() if (~has_inv).any() else None
    ded_acc = (ok.ai_deduction_reason == ok.deduction_reason).mean()
    summary = {"items": len(df), "errors": int(len(df) - len(ok)),
               "correct_invoice_recommendation": round(float(inv_acc), 3),
               "correctly_declined_when_no_invoice": None if none_acc is None else round(float(none_acc), 3),
               "deduction_reason_accuracy": None if ded_acc is None else round(float(ded_acc), 3),
               "invalid_candidate_ids": int((~ok.valid_candidate).sum())}
    (OUT / "ai_review_metrics.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
