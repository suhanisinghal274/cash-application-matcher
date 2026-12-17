"""Apple's working capital from public SEC filings (10-K XBRL facts).

Computes, per fiscal year: revenue, gross margin, DSO, DIO, DPO and the cash
conversion cycle, then writes a CSV, a chart and a short markdown note.

Uses only SEC's public company-facts API. SEC asks every script to identify itself:
set SEC_USER_AGENT to "Your Name your.email@example.com" before running.

    python analysis/apple_working_capital.py
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

CIK = "0000320193"   # Apple Inc.
URL = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{CIK}.json"
OUT = Path(__file__).parent / "output"
CONCEPTS = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet", "Revenues"],
    "cogs": ["CostOfGoodsAndServicesSold", "CostOfRevenue", "CostOfGoodsSold"],
    "receivables": ["AccountsReceivableNetCurrent"],
    "inventory": ["InventoryNet"],
    "payables": ["AccountsPayableCurrent"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
}


def fetch() -> dict:
    cache = OUT / "companyfacts.json"
    if cache.exists():
        return json.loads(cache.read_text())
    ua = os.environ.get("SEC_USER_AGENT")
    if not ua:
        sys.exit('Set SEC_USER_AGENT first, e.g.  $env:SEC_USER_AGENT = "Your Name you@example.com"')
    req = urllib.request.Request(URL, headers={"User-Agent": ua, "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read())
    OUT.mkdir(exist_ok=True)
    cache.write_text(json.dumps(data))
    return data


def annual(facts: dict, names: list[str], flow: bool) -> pd.Series:
    """Fiscal-year values from 10-K filings. Flows need a ~1-year period; balances are point-in-time."""
    gaap = facts["facts"]["us-gaap"]
    best = pd.Series(dtype=float)
    for n in names:
        if n not in gaap:
            continue
        rows = pd.DataFrame(gaap[n]["units"].get("USD", []))
        if rows.empty:
            continue
        rows = rows[rows.form.eq("10-K")]
        if flow:
            rows = rows.dropna(subset=["start"])
            days = (pd.to_datetime(rows.end) - pd.to_datetime(rows.start)).dt.days
            rows = rows[(days > 350) & (days < 380)]
        rows["fy_end"] = pd.to_datetime(rows.end)
        s = rows.sort_values("filed").groupby("fy_end").val.last()
        best = s.combine_first(best)
    best.index = best.index.year
    return best.groupby(level=0).last()


def main() -> None:
    facts = fetch()
    df = pd.DataFrame({k: annual(facts, v, flow=k in ("revenue", "cogs", "operating_cash_flow"))
                       for k, v in CONCEPTS.items()}).dropna(subset=["revenue", "cogs"]).tail(10)
    df["gross_margin_pct"] = (1 - df.cogs / df.revenue) * 100
    df["dso_days"] = df.receivables / df.revenue * 365
    df["dio_days"] = df.inventory / df.cogs * 365
    df["dpo_days"] = df.payables / df.cogs * 365
    df["ccc_days"] = df.dso_days + df.dio_days - df.dpo_days
    OUT.mkdir(exist_ok=True)
    df.round(1).to_csv(OUT / "apple_working_capital.csv")

    fig, ax = plt.subplots(1, 2, figsize=(12, 4.5))
    df[["dso_days", "dio_days", "dpo_days", "ccc_days"]].plot(ax=ax[0], marker="o")
    ax[0].axhline(0, color="grey", lw=0.8)
    ax[0].set_title("Apple working-capital days (fiscal years)")
    ax[0].set_ylabel("days")
    (df.revenue / 1e9).plot(kind="bar", ax=ax[1], color="#4C78A8")
    ax[1].set_title("Revenue (USD bn)")
    fig.tight_layout()
    fig.savefig(OUT / "apple_working_capital.png", dpi=150)

    last = df.iloc[-1]
    note = f"""# Apple working capital, FY{df.index[0]}-FY{df.index[-1]} (from SEC 10-K data)

| FY | Revenue (USD bn) | Gross margin | DSO | DIO | DPO | Cash conversion cycle |
|---|---|---|---|---|---|---|
""" + "\n".join(f"| {y} | {r.revenue/1e9:,.1f} | {r.gross_margin_pct:.1f}% | {r.dso_days:.0f} | {r.dio_days:.0f} | {r.dpo_days:.0f} | {r.ccc_days:.0f} |"
                for y, r in df.iterrows()) + f"""

In FY{df.index[-1]} the cash conversion cycle was **{last.ccc_days:.0f} days**: Apple pays suppliers after about
{last.dpo_days:.0f} days but collects from customers in about {last.dso_days:.0f} days and holds only about
{last.dio_days:.0f} days of inventory. A negative cycle means suppliers fund working capital.

Why this matters for a finance operations team: every day of DSO on this revenue base is roughly
USD {last.revenue/365/1e9:,.2f} bn of cash. Faster, more accurate cash application lowers unapplied cash
and keeps reported DSO and customer credit positions correct.

Notes: DSO uses year-end trade receivables only (Apple also reports large vendor non-trade receivables),
so it is a simplification. Figures are as reported in 10-K XBRL facts; check against the filings before quoting.
"""
    (OUT / "apple_working_capital.md").write_text(note)
    print(note)


if __name__ == "__main__":
    main()
