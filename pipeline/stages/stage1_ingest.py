"""Stage 1 — Bronze layer: raw ingestion + validation rules 1-5.

Loads a source CSV into DuckDB (simulating a Databricks raw Delta table),
runs the 5 Bronze Great Expectations rules against it, persists the table
to data/bronze/bronze.duckdb, and writes a JSON validation report to
validation/reports/.

Usage:
    python pipeline/stages/stage1_ingest.py [source_csv]
"""

import json
import os
import sys

import duckdb

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from validation.rules.rules import run_bronze_validation

DEFAULT_SOURCE = os.path.join(PROJECT_ROOT, "data", "raw", "sales_data.csv")
BRONZE_DB = os.path.join(PROJECT_ROOT, "data", "bronze", "bronze.duckdb")
REPORT_DIR = os.path.join(PROJECT_ROOT, "validation", "reports")


def ingest(source_csv=DEFAULT_SOURCE):
    """Loads source_csv into the Bronze DuckDB table, returns it as a DataFrame."""
    os.makedirs(os.path.dirname(BRONZE_DB), exist_ok=True)
    con = duckdb.connect(BRONZE_DB)
    con.execute(
        "CREATE OR REPLACE TABLE bronze_sales AS "
        "SELECT * FROM read_csv(?, header=True, types={'order_date': 'VARCHAR'})",
        [source_csv],
    )
    df = con.execute("SELECT * FROM bronze_sales").df()
    con.close()
    return df


def write_report(rule_results, source_csv):
    os.makedirs(REPORT_DIR, exist_ok=True)
    report = {
        "stage": "bronze",
        "source": source_csv,
        "rules_passed": sum(1 for r in rule_results if r["success"]),
        "rules_failed": sum(1 for r in rule_results if not r["success"]),
        "rules": rule_results,
    }
    report_path = os.path.join(REPORT_DIR, "bronze_validation_report.json")
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2, default=str)
    return report_path, report


def run(source_csv=DEFAULT_SOURCE):
    df = ingest(source_csv)
    rule_results = run_bronze_validation(df, source_path=source_csv)
    report_path, report = write_report(rule_results, source_csv)

    print(f"Bronze ingestion: {len(df)} rows loaded from {source_csv}")
    print(f"Bronze table persisted to {BRONZE_DB}")
    for r in rule_results:
        status = "PASS" if r["success"] else "FAIL"
        print(f"  Rule {r['rule_id']} ({r['name']}): {status}")
    print(f"Report written to {report_path}")

    return df, report


if __name__ == "__main__":
    source = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SOURCE
    run(source)
