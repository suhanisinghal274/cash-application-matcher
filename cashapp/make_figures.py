"""Static figures from the run: a README/LinkedIn summary image and the LinkedIn carousel PDF.

    python -m cashapp.make_figures
Writes docs/dashboard.png, docs/carousel.pdf (7 slides, 1080x1350) and docs/carousel/slide_N.png.
"""
import json
import textwrap
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.backends.backend_pdf import PdfPages

OUT, DOCS = Path("outputs"), Path("docs")
INK, MUTED, BLUE, GREEN, AMBER, GREY = "#1d1d1f", "#6e6e73", "#2E6FD8", "#2E9E5B", "#D98E04", "#C7C7CC"
REPO = "github.com/suhanisinghal274/cash-application-matcher"
m = json.loads((OUT / "metrics.json").read_text())
plt.rcParams.update({"font.family": "DejaVu Sans", "axes.spines.top": False, "axes.spines.right": False})


def pct(x, d=1):
    return f"{x * 100:.{d}f}%"


def dashboard():
    fig = plt.figure(figsize=(14, 8.6), dpi=130)
    fig.text(0.04, 0.95, "Cash application: auto-match with controls", fontsize=22, weight="bold", color=INK)
    fig.text(0.04, 0.915, "Synthetic order-to-cash data · held-out test set of 797 bank lines", fontsize=12, color=MUTED)
    ml, n_auto = m["ml"], round(m["ml"]["auto_match_rate"] * m["ml"]["payments"])
    tiles = [("Lines auto-applied", pct(ml["auto_match_rate"])), ("Value auto-applied", pct(ml["auto_match_rate_by_value"])),
             ("Wrong postings", f"0 of {n_auto}"), ("Left fully manual", pct(ml["exception_or_manual_rate"])),
             ("Hours saved / 1,000 lines", f"{ml['est_hours_saved_per_1000_lines']}")]
    for i, (k, v) in enumerate(tiles):
        x = 0.04 + i * 0.19
        fig.patches.append(plt.Rectangle((x, 0.76), 0.175, 0.12, transform=fig.transFigure, color="#F5F5F7", zorder=0))
        fig.text(x + 0.012, 0.845, k, fontsize=11, color=MUTED)
        fig.text(x + 0.012, 0.778, v, fontsize=24, weight="bold", color=INK)

    # Layer comparison: stacked share of lines auto / review / manual
    ax = fig.add_axes([0.15, 0.10, 0.36, 0.56])
    names = ["Exact-reference\nrule", "+ typo repair,\ncustomer ID", "ML scoring\n+ controls", "Final: ML, or\nrule & ML agree"]
    keys = ["rules", "rules_plus", "ml_only", "ml"]
    auto = [m[k]["auto_match_rate"] for k in keys]
    rev = [m[k]["review_rate"] for k in keys]
    man = [m[k]["exception_or_manual_rate"] for k in keys]
    y = range(len(keys))[::-1]
    ax.barh(y, auto, color=BLUE, label="Auto-applied")
    ax.barh(y, rev, left=auto, color=AMBER, label="Review with suggestion")
    ax.barh(y, man, left=[a + r for a, r in zip(auto, rev)], color=GREY, label="Fully manual")
    for yi, a in zip(y, auto):
        ax.text(a - 0.01, yi, pct(a), ha="right", va="center", color="white", weight="bold", fontsize=11)
    ax.set_yticks(list(y), names, fontsize=11)
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_title("Share of bank lines by handling, per layer", loc="left", fontsize=13, weight="bold", color=INK)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.07), ncol=3, frameon=False, fontsize=10)

    # Exception reasons
    ax2 = fig.add_axes([0.62, 0.40, 0.34, 0.27])
    er = pd.read_csv(OUT / "tableau" / "exception_reasons.csv").groupby("reason").bank_lines.sum().sort_values().tail(6)
    labels = [textwrap.fill(r, 34) for r in er.index]
    ax2.barh(labels, er.values, color=AMBER)
    ax2.set_title("Why lines go to a person (full run)", loc="left", fontsize=13, weight="bold", color=INK)
    ax2.tick_params(labelsize=9)

    # Unapplied cash ageing
    ax3 = fig.add_axes([0.62, 0.08, 0.34, 0.22])
    ag = pd.read_csv(OUT / "tableau" / "unapplied_cash_ageing.csv").groupby("age_bucket").value_sgd.sum()
    ag = ag.reindex(["0-7 days", "8-14 days", "15-30 days"]) / 1e6
    ax3.bar(ag.index, ag.values, color=GREY)
    ax3.set_title("Cash not yet applied, by age (SGD m)", loc="left", fontsize=13, weight="bold", color=INK)
    DOCS.mkdir(exist_ok=True)
    fig.savefig(DOCS / "dashboard.png", facecolor="white")
    plt.close(fig)


def slide(pdf, n, title, body, accent=BLUE, big=None):
    fig = plt.figure(figsize=(10.8, 13.5), dpi=100)
    fig.patches.append(plt.Rectangle((0, 0.97), 1, 0.03, transform=fig.transFigure, color=accent))
    fig.text(0.08, 0.90, f"{n}/7", fontsize=20, color=MUTED)
    fig.text(0.08, 0.80, textwrap.fill(title, 24), fontsize=46, weight="bold", color=INK, va="top", linespacing=1.15)
    title_lines = len(textwrap.wrap(title, 24))
    y = 0.80 - 0.058 * title_lines - 0.07
    if big:
        fig.text(0.08, y, big, fontsize=64, weight="bold", color=accent, va="top")
        y -= 0.10
    for line in body:
        if not line:
            y -= 0.025
            continue
        wrapped = textwrap.fill(line, 40)
        fig.text(0.08, y, wrapped, fontsize=26, color=INK, va="top", linespacing=1.35)
        y -= 0.04 * (wrapped.count("\n") + 1) + 0.022
    fig.text(0.08, 0.04, REPO, fontsize=16, color=MUTED)
    pdf.savefig(fig)
    (DOCS / "carousel").mkdir(exist_ok=True)
    fig.savefig(DOCS / "carousel" / f"slide_{n}.png", facecolor="white")
    plt.close(fig)


def carousel():
    ml, r = m["ml"], m["rules"]
    n_auto = round(ml["auto_match_rate"] * ml["payments"])
    with PdfPages(DOCS / "carousel.pdf") as pdf:
        slide(pdf, 1, "Order-to-cash in 7 slides", ["Where AI helps.", "And where it shouldn't decide.", "", "Swipe →"])
        slide(pdf, 2, "The flow", ["Order → credit check → invoice → receivable → payment",
                                   "→ CASH APPLICATION",
                                   "→ collections → reconciliation"])
        slide(pdf, 3, "Cash application = matching money to invoices",
              ["Easy when the remittance is clean. Most aren't:", "• missing or mistyped invoice numbers",
               "• bank fees and 2% discounts deducted", "• one payment, several invoices", "• PO numbers that look like invoices"], accent=AMBER)
        slide(pdf, 4, "Why it matters", ["Unapplied cash inflates receivables and DSO.",
                                         "A wrong posting is worse: it corrupts a customer's balance and triggers wrong dunning."], accent=AMBER)
        slide(pdf, 5, "Precision first", [f"of lines auto-applied, with 0 wrong postings in {n_auto} test cases.",
                                          f"A plain exact-reference rule: {pct(r['auto_match_rate'])}.",
                                          "Threshold set to a 99.5% precision target, then coverage maximised."],
              accent=GREEN, big=pct(ml["auto_match_rate"]))
        slide(pdf, 6, "Where AI fits", ["✓ Reading messy remittances", "✓ Ranking candidate matches",
                                        "✓ Drafting the reviewer's explanation", "",
                                        "✗ Posting entries", "✗ Setting tolerances", "✗ Approving disputes"])
        slide(pdf, 7, "The controls are the product", ["Open-invoice and duplicate checks", "Currency check",
                                                       "Fee and discount tolerances", "Disputes always go to a person",
                                                       "", "Code and write-up on GitHub ↓"], accent=GREEN)


if __name__ == "__main__":
    dashboard()
    carousel()
    print("wrote docs/dashboard.png and docs/carousel.pdf")
