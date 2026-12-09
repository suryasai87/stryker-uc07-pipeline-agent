#!/usr/bin/env python3
"""fx_rate_extract.py - daily exchange-rate extract for the TCURR staging load (FIN_DW).

Runs at 01:15 UTC on infa-prod-01 before wf_FGL_GL_BALANCE and wf_O2C_SALES_ORDER_FACT.
Pulls the daily average (KURST = 'M') rate to USD for every currency the company codes and sales
organisations use and writes /data/inbound/fx/tcurr_daily_YYYYMMDD.csv, which the STG_TCURR session
loads. LKP_FX_RATE (O2C) and LKP_FX_DAILY (FGL) read STG_TCURR on the posting / order date.
"""
import csv
import datetime as dt
import os
import sys

import cx_Oracle
import requests

RATE_API = "https://fx-gateway.internal.example/api/v2/daily-average"
DB_USER = "fin_stage"
DB_PASSWORD = "Fx_Extract_2020!"
DB_DSN = "oradwprd.internal.example:1521/FINDW"
CURRENCIES = ["EUR", "GBP", "CHF", "JPY", "AUD", "CAD"]
OUT_DIR = "/data/inbound/fx"


def fetch_rates(business_date: dt.date) -> dict:
    resp = requests.get(RATE_API, params={"date": business_date.isoformat(), "to": "USD",
                                          "from": ",".join(CURRENCIES)}, timeout=30)
    resp.raise_for_status()
    return {r["from"]: float(r["rate"]) for r in resp.json()["rates"]}


def write_flat_file(business_date: dt.date, rates: dict) -> str:
    path = os.path.join(OUT_DIR, f"tcurr_daily_{business_date:%Y%m%d}.csv")
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["KURST", "FCURR", "TCURR", "GDATU", "UKURS"])
        for cur, rate in sorted(rates.items()):
            w.writerow(["M", cur, "USD", business_date.strftime("%Y%m%d"), f"{rate:.6f}"])
    return path


def record_run(business_date: dt.date, path: str) -> None:
    conn = cx_Oracle.connect(DB_USER, DB_PASSWORD, DB_DSN)
    cur = conn.cursor()
    cur.execute("INSERT INTO FIN_DW.W_ETL_FILE_LOG (FILE_NAME, BUSINESS_DT, LOADED_TS) VALUES (:1, :2, SYSDATE)",
                [os.path.basename(path), business_date])
    conn.commit()
    conn.close()


def main() -> int:
    business_date = dt.date.today() - dt.timedelta(days=1)
    rates = fetch_rates(business_date)
    missing = [c for c in CURRENCIES if c not in rates]
    if missing:
        print(f"missing rates for {missing}", file=sys.stderr)
        return 2
    path = write_flat_file(business_date, rates)
    record_run(business_date, path)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
