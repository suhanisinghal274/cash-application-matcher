"""Apple's FY2026 inventory build, from SEC XBRL company facts.

Writes data/quarterly.csv, data/ccc_change.csv, data/commitments.csv (all Tableau-ready) and chart.png.
The first run downloads the facts. SEC asks scripts to identify themselves, so set SEC_USER_AGENT first.

    python build_data.py
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

HERE = Path(__file__).parent
DATA, CACHE = HERE / "data", HERE / "companyfacts.json"
URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
POINTS = {
    "inventory": "InventoryNet",
    "components": "InventoryRawMaterialsAndPurchasedPartsNetOfReserves",   # not disclosed every quarter
    "finished_goods": "InventoryFinishedGoodsNetOfReserves",
    "payables": "AccountsPayableCurrent",
    "receivables": "AccountsReceivableNetCurrent",
    "vendor_nontrade_receivables": "NontradeReceivablesCurrent",
}
# Typed in from the filings' text (not in XBRL), USD bn: total, and the part due within 12 months.
COMMITMENTS = [("2025-09-27", 56.2, 55.4, "FY2025 10-K"), ("2026-06-27", 57.0, 56.2, "Q3 FY2026 10-Q"),
               ("2026-09-26", 89.7, 82.7, "FY2026 10-K")]


def load() -> dict:
    if not CACHE.exists():
        ua = os.environ.get("SEC_USER_AGENT") or sys.exit("Set SEC_USER_AGENT first (name and contact email).")
        with urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": ua}), timeout=60) as r:
            CACHE.write_bytes(r.read())
    return json.loads(CACHE.read_text())["facts"]["us-gaap"]


def flow(gaap: dict, tag: str) -> pd.DataFrame:
    d = pd.DataFrame(gaap[tag]["units"]["USD"]).dropna(subset=["start"])
    d["start"], d["end"] = pd.to_datetime(d.start), pd.to_datetime(d.end)
    d["days"] = (d.end - d.start).dt.days + 1
    return d.sort_values("filed").drop_duplicates(["start", "end"], keep="last")


def quarterly_flow(d: pd.DataFrame) -> pd.DataFrame:
    """Three-month values. Q4 is never reported on its own, so it is the full year minus nine months."""
    out = {r.end: (r.val, r.days) for r in d[d.days.between(80, 100)].itertuples()}
    nine = {r.start: r for r in d[d.days.between(260, 285)].itertuples()}
    for y in d[d.days.between(350, 380)].itertuples():
        if y.end not in out and y.start in nine:
            out[y.end] = (y.val - nine[y.start].val, y.days - nine[y.start].days)
    return pd.DataFrame.from_dict(out, orient="index", columns=["val", "days"]).sort_index()


def build() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    g = load()
    q = pd.DataFrame({k: pd.DataFrame(g[t]["units"]["USD"]).sort_values("filed").groupby("end").val.last()
                      for k, t in POINTS.items()})
    q.index = pd.to_datetime(q.index)
    cogs = flow(g, "CostOfGoodsAndServicesSold")
    rev = flow(g, "RevenueFromContractWithCustomerExcludingAssessedTax")
    qc, qr = quarterly_flow(cogs), quarterly_flow(rev)
    q = q.join(qc.rename(columns={"val": "cogs_quarter", "days": "days_in_quarter"}), how="inner")
    q["revenue_quarter"] = qr.val
    q = q[q.index >= "2021-12-01"]
    q["dio_quarter"] = q.inventory / q.cogs_quarter * q.days_in_quarter
    q["dpo_quarter"] = q.payables / q.cogs_quarter * q.days_in_quarter
    q["dso_quarter"] = q.receivables / q.revenue_quarter * q.days_in_quarter
    q["ccc_quarter"] = q.dso_quarter + q.dio_quarter - q.dpo_quarter
    fq = {12: 1, 1: 1, 3: 2, 4: 2, 6: 3, 7: 3, 9: 4, 10: 4}
    q.insert(0, "fiscal_quarter", [fq[d.month] for d in q.index])
    q.insert(0, "fiscal_year", [d.year + 1 if d.month == 12 else d.year for d in q.index])
    money = ["inventory", "components", "finished_goods", "payables", "receivables", "vendor_nontrade_receivables",
             "cogs_quarter", "revenue_quarter"]
    q[money] = q[money] / 1e9
    q = q.rename(columns={c: c + "_usd_bn" for c in money})
    q.index.name = "period_end"

    def year(d, end):
        return d[(d.end == end) & d.days.between(350, 380)].val.iloc[-1] / 1e9
    ann = {}
    for fy, end in ((2025, "2025-09-27"), (2026, "2026-09-26")):
        c, r, b = year(cogs, end), year(rev, end), q.loc[end]
        ann[fy] = {"cogs": c, "DSO": b.receivables_usd_bn / r * 365, "DIO": b.inventory_usd_bn / c * 365,
                   "DPO": b.payables_usd_bn / c * 365}
    a, b = ann[2025], ann[2026]
    sign = {"DIO": 1, "DSO": 1, "DPO": -1}
    names = {"DIO": "Inventory days", "DSO": "Receivable days", "DPO": "Payable days"}
    ch = pd.DataFrame([{"driver": names[k], "fy2025_days": a[k], "fy2026_days": b[k],
                        "effect_on_cycle_days": s * (b[k] - a[k])} for k, s in sign.items()])
    tot = lambda x: x["DSO"] + x["DIO"] - x["DPO"]
    ch.loc[len(ch)] = ["Cash conversion cycle", tot(a), tot(b), tot(b) - tot(a)]
    com = pd.DataFrame(COMMITMENTS, columns=["period_end", "manufacturing_obligations_usd_bn", "due_within_12m_usd_bn", "source"])
    com["due_later_usd_bn"] = (com.manufacturing_obligations_usd_bn - com.due_within_12m_usd_bn).round(1)
    normal = q.loc["2025-09-27"].inventory_usd_bn / a["cogs"] * b["cogs"]
    print(f"Inventory if FY2025 days had held: {normal:.2f}bn; excess {q.iloc[-1].inventory_usd_bn - normal:.2f}bn")
    return q, ch, com


def chart(q: pd.DataFrame, ch: pd.DataFrame) -> None:
    INK, MUTED, GREY, BLUE, ORANGE = "#191919", "#666666", "#c9c9c9", "#257de0", "#f47230"
    plt.rcParams.update({"font.family": "Arial", "font.size": 9, "text.color": INK, "axes.edgecolor": GREY})
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.4, 2.45), gridspec_kw={"width_ratios": [1.45, 1], "wspace": 0.75})
    v = q.inventory_usd_bn.values
    a.bar(range(len(v)), v, width=0.72, color=[GREY] * (len(v) - 2) + [BLUE] * 2)
    for i in (len(v) - 5, len(v) - 2, len(v) - 1):
        a.text(i + (0.35 if i == len(v) - 2 else 0), v[i] + 0.3, f"{v[i]:.1f}", ha="right" if i == len(v) - 2 else "center", fontsize=8.5, weight="bold")
    q4 = [i for i, x in enumerate(q.fiscal_quarter) if x == 4]
    a.set_xticks(q4, [f"Sep '{str(q.fiscal_year.iloc[i])[2:]}" for i in q4], color=MUTED, fontsize=8)
    a.set_yticks([]); a.set_ylim(0, 17)
    a.set_title("Inventory at quarter end, USD bn", loc="left", fontsize=9.5, weight="bold")
    d = ch.iloc[::-1]
    e = d.effect_on_cycle_days.values
    b.barh(d.driver, e, height=0.58, color=[INK if n.startswith("Cash") else ORANGE if x > 0 else BLUE for n, x in zip(d.driver, e)])
    for i, x in enumerate(e):
        b.text(x + (0.5 if x > 0 else -0.5), i, f"{x:+.1f}".replace("-", "\u2212"), va="center", ha="left" if x > 0 else "right", fontsize=8.5, weight="bold")
    b.axvline(0, color=MUTED, lw=0.8); b.set_xlim(-12.5, 16.5); b.set_xticks([])
    b.set_title("Effect on cash cycle, days", loc="left", fontsize=9.5, weight="bold")
    for x in (a, b):
        x.tick_params(length=0)
        for s in ("top", "right", "left"):
            x.spines[s].set_visible(False)
    b.spines["bottom"].set_visible(False)
    fig.savefig(HERE / "chart.png", dpi=250, bbox_inches="tight", facecolor="white")


if __name__ == "__main__":
    q, ch, com = build()
    DATA.mkdir(exist_ok=True)
    q.round(3).to_csv(DATA / "quarterly.csv", date_format="%Y-%m-%d")
    ch.round(1).to_csv(DATA / "ccc_change.csv", index=False)
    com.to_csv(DATA / "commitments.csv", index=False)
    chart(q, ch)
    print(q.round(2).to_string()); print(ch.round(1).to_string()); print(com.to_string())
