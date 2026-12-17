"""Cash-application control room. Run: streamlit run app/streamlit_app.py"""
import json
from pathlib import Path

import pandas as pd
import streamlit as st

OUT = Path(__file__).resolve().parents[1] / "outputs"
st.set_page_config(page_title="Cash Application Matcher", layout="wide")

metrics = json.loads((OUT / "metrics.json").read_text())
mr = pd.read_csv(OUT / "match_results.csv")
tab = OUT / "tableau"
ai_path = OUT / "ai_suggestions.jsonl"
ai = pd.DataFrame([json.loads(l) for l in ai_path.read_text().splitlines() if l.strip()]) if ai_path.exists() else None

st.title("Cash application: auto-match with controls")
st.caption("Synthetic order-to-cash data. Test-set metrics; the queues below show the full run.")

ml = metrics["ml"]
c = st.columns(5)
c[0].metric("Lines auto-applied", f"{ml['auto_match_rate']:.1%}")
c[1].metric("Value auto-applied", f"{ml['auto_match_rate_by_value']:.1%}")
c[2].metric("Auto-apply precision", f"{ml['auto_precision']:.2%}", help="Share of automatic applications that were right")
c[3].metric("Sent to review", f"{ml['review_rate']:.1%}")
c[4].metric("Hours saved / 1,000 lines", ml["est_hours_saved_per_1000_lines"],
            help="Assumes 4 min manual, 1.5 min review, 8 min exception per line")

st.subheader("What each layer adds")
layers = pd.DataFrame({k: metrics[k] for k in ["rules", "rules_plus", "ml_only", "ml"]}).T
layers.index = ["Exact reference rule", "+ typo repair, customer ID, fee tolerance", "ML scoring with controls", "Final: ML, or rule and ML agree"]
view = pd.DataFrame({
    "Lines auto-applied": layers.auto_match_rate.map("{:.1%}".format),
    "Value auto-applied": layers.auto_match_rate_by_value.map("{:.1%}".format),
    "Precision": layers.auto_precision.map("{:.2%}".format),
    "Wrong postings": layers.misapplications.astype(int),
    "To review": layers.review_rate.map("{:.1%}".format),
    "Fully manual": layers.exception_or_manual_rate.map("{:.1%}".format),
    "Hours saved / 1,000 lines": layers.est_hours_saved_per_1000_lines,
})
st.dataframe(view, width="stretch")

left, right = st.columns(2)
with left:
    st.subheader("Why lines go to a person")
    st.dataframe(pd.read_csv(tab / "exception_reasons.csv"), width="stretch", hide_index=True)
with right:
    st.subheader("Unapplied cash ageing (SGD)")
    age = pd.read_csv(tab / "unapplied_cash_ageing.csv")
    st.bar_chart(age.pivot_table(index="age_bucket", columns="decision", values="value_sgd", aggfunc="sum")
                 .reindex(["0-7 days", "8-14 days", "15-30 days"]), sort=False)

st.subheader("Daily cash received (SGD)")
st.area_chart(pd.read_csv(tab / "daily_cash_applied.csv").set_index("value_date"))

st.subheader("Review queue")
q = mr[mr.decision == "review"][["payment_id", "value_date", "payer_name", "currency", "amount",
                                 "remittance_text", "reason", "suggestions"]]
if ai is not None:
    q = q.merge(ai[["payment_id", "recommended_invoices", "recommended_action", "deduction_reason",
                    "confidence", "explanation"]], on="payment_id", how="left")
    st.caption("Claude's recommendation is shown beside the engine's suggestions. A person approves every item.")
st.dataframe(q, width="stretch", hide_index=True)

c1, c2 = st.columns(2)
c1.subheader("AR ageing after this run")
c1.dataframe(pd.read_csv(tab / "ar_ageing_after_run.csv"), width="stretch", hide_index=True)
c2.subheader("DSO")
c2.dataframe(pd.read_csv(tab / "dso.csv"), width="stretch", hide_index=True)
