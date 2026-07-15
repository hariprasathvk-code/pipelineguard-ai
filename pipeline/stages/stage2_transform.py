"""Stage 2 — Silver layer: Bronze -> Silver transformation + validation rules 6-9.

Re-ingests via Stage 1, joins the result with the customers dimension,
computes total_amount = quantity * unit_price, persists the Silver table
to data/silver/silver.duckdb, and runs the 4 Silver Great Expectations
rules. Writes a JSON report to validation/reports/.

Usage:
    python pipeline/stages/stage2_transform.py [source_csv]
"""

import json
import os
import sys

import duckdb
import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from pipeline.stages.stage1_ingest import DEFAULT_SOURCE, ingest as ingest_bronze
from validation.rules.rules import run_silver_validation

CUSTOMERS_CSV = os.path.join(PROJECT_ROOT, "data", "raw", "customers.csv")
SILVER_DB = os.path.join(PROJECT_ROOT, "data", "silver", "silver.duckdb")
REPORT_DIR = os.path.join(PROJECT_ROOT, "validation", "reports")


def transform(source_csv=DEFAULT_SOURCE, customers_csv=None):
    """Runs Bronze ingestion, joins with customers, computes total_amount,
    persists the Silver table, and returns it as a DataFrame.

    customers_csv must match the customer_id universe of source_csv --
    e.g. a Kaggle-derived sales file needs its own Kaggle-derived
    customers file (different ID scheme), not the synthetic default."""
    bronze_df = ingest_bronze(source_csv)
    customers_csv = customers_csv or CUSTOMERS_CSV

    os.makedirs(os.path.dirname(SILVER_DB), exist_ok=True)
    con = duckdb.connect(SILVER_DB)
    con.register("bronze_view", bronze_df)
    con.execute(
        "CREATE OR REPLACE TABLE customers AS SELECT * FROM read_csv(?, header=True)",
        [customers_csv],
    )
    con.execute("""
        CREATE OR REPLACE TABLE silver_sales AS
        SELECT
            b.order_id, b.customer_id, c.customer_name, b.customer_age,
            b.product, b.category, b.quantity, b.unit_price,
            ROUND(TRY_CAST(b.quantity AS DOUBLE) * TRY_CAST(b.unit_price AS DOUBLE), 2) AS total_amount,
            b.order_date, b.region
        FROM bronze_view b
        LEFT JOIN customers c ON b.customer_id = c.customer_id
    """)
    df = con.execute("SELECT * FROM silver_sales").df()
    con.close()
    return df


def write_report(rule_results, source_csv):
    os.makedirs(REPORT_DIR, exist_ok=True)
    report = {
        "stage": "silver",
        "source": source_csv,
        "rules_passed": sum(1 for r in rule_results if r["success"]),
        "rules_failed": sum(1 for r in rule_results if not r["success"]),
        "rules": rule_results,
    }
    report_path = os.path.join(REPORT_DIR, "silver_validation_report.json")
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2, default=str)
    return report_path, report


def run(source_csv=DEFAULT_SOURCE, customers_csv=None):
    customers_csv = customers_csv or CUSTOMERS_CSV
    df = transform(source_csv, customers_csv)
    customer_ids = pd.read_csv(customers_csv)["customer_id"].tolist()
    rule_results = run_silver_validation(df, customer_ids)
    report_path, report = write_report(rule_results, source_csv)

    print(f"Silver transform: {len(df)} rows joined and computed from {source_csv}")
    print(f"Silver table persisted to {SILVER_DB}")
    for r in rule_results:
        status = "PASS" if r["success"] else "FAIL"
        print(f"  Rule {r['rule_id']} ({r['name']}): {status}")
    print(f"Report written to {report_path}")

    return df, report


if __name__ == "__main__":
    source = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SOURCE
    customers = sys.argv[2] if len(sys.argv) > 2 else None
    run(source, customers)
