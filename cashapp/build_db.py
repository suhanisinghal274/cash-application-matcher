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
    con.executescript(Path("sql/schema.sql").read_text())
    load = lambda df, table: df.to_sql(table, con, index=False, if_exists="append")
    load(pd.read_csv(DATA / "customers.csv"), "customers")
    load(pd.read_csv(DATA / "invoices.csv"), "invoices")
    load(pd.read_csv(DATA / "bank_payments.csv"), "bank_payments")
    mr = pd.read_csv(OUT / "match_results.csv")
    load(mr.drop(columns=["true_invoices", "scenario", "deduction_reason"]), "match_results")
    load(pd.DataFrame({"currency": list(FX_TO_SGD), "to_sgd": list(FX_TO_SGD.values())}), "fx_rates")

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
