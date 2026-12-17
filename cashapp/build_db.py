"""Load the run into SQLite and export the finance queries as Tableau-ready CSVs."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pandas as pd

from .evaluate import FX_TO_SGD

DATA, OUT = Path("data"), Path("outputs")


def main() -> None:
    db = OUT / "cashapp.db"
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    pd.read_csv(DATA / "customers.csv").to_sql("customers", con, index=False)
    pd.read_csv(DATA / "invoices.csv").to_sql("invoices", con, index=False)
    pd.read_csv(DATA / "bank_payments.csv").to_sql("bank_payments", con, index=False)
    mr = pd.read_csv(OUT / "match_results.csv")
    mr.drop(columns=["true_invoices", "scenario", "deduction_reason"]).to_sql("match_results", con, index=False)
    pd.DataFrame({"currency": list(FX_TO_SGD), "to_sgd": list(FX_TO_SGD.values())}).to_sql("fx_rates", con, index=False)

    tab = OUT / "tableau"
    tab.mkdir(exist_ok=True)
    sql = Path("sql/queries.sql").read_text()
    for name, body in re.findall(r"-- name: (\w+)\n(.*?;)", sql, flags=re.S):
        df = pd.read_sql_query(body, con)
        df.to_csv(tab / f"{name}.csv", index=False)
        print(f"\n== {name} ({len(df)} rows)\n{df.head(8).to_string(index=False)}")
    mr.to_csv(tab / "match_results.csv", index=False)
    con.close()


if __name__ == "__main__":
    main()
