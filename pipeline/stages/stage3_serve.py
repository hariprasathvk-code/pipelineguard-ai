"""Stage 3 — Gold layer: Silver -> Gold serving + validation rules 10-12.

Persists the Silver transform output as the Gold table (the final curated
form served downstream), exports a CSV to dashboard/exports/ for Power BI
to connect to, and runs the 3 Gold Great Expectations rules. Writes a
JSON report to validation/reports/.

Usage:
    python pipeline/stages/stage3_serve.py [source_csv]
"""

import json
import os
import sys

import duckdb

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from pipeline.stages.stage2_transform import DEFAULT_SOURCE, transform as transform_silver
from validation.rules.rules import run_gold_validation

GOLD_DB = os.path.join(PROJECT_ROOT, "data", "gold", "gold.duckdb")
DASHBOARD_EXPORT = os.path.join(PROJECT_ROOT, "dashboard", "exports", "gold_sales.csv")
REPORT_DIR = os.path.join(PROJECT_ROOT, "validation", "reports")


def serve(source_csv=DEFAULT_SOURCE, customers_csv=None, dashboard_export=None):
    """Runs Bronze + Silver, persists the result as the Gold table, exports
    a CSV for Power BI, and returns it as a DataFrame."""
    silver_df = transform_silver(source_csv, customers_csv)
    dashboard_export = dashboard_export or DASHBOARD_EXPORT

    os.makedirs(os.path.dirname(GOLD_DB), exist_ok=True)
    con = duckdb.connect(GOLD_DB)
    con.register("silver_view", silver_df)
    con.execute("CREATE OR REPLACE TABLE gold_sales AS SELECT * FROM silver_view")
    df = con.execute("SELECT * FROM gold_sales").df()
    con.close()

    os.makedirs(os.path.dirname(dashboard_export), exist_ok=True)
    df.to_csv(dashboard_export, index=False)

    return df


def write_report(rule_results, source_csv):
    os.makedirs(REPORT_DIR, exist_ok=True)
    report = {
        "stage": "gold",
        "source": source_csv,
        "rules_passed": sum(1 for r in rule_results if r["success"]),
        "rules_failed": sum(1 for r in rule_results if not r["success"]),
        "rules": rule_results,
    }
    report_path = os.path.join(REPORT_DIR, "gold_validation_report.json")
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2, default=str)
    return report_path, report


def run(source_csv=DEFAULT_SOURCE, reference_date=None, customers_csv=None, dashboard_export=None):
    dashboard_export = dashboard_export or DASHBOARD_EXPORT
    df = serve(source_csv, customers_csv, dashboard_export)
    rule_results = run_gold_validation(df, reference_date=reference_date)
    report_path, report = write_report(rule_results, source_csv)

    print(f"Gold serve: {len(df)} rows persisted from {source_csv}")
    print(f"Gold table persisted to {GOLD_DB}")
    print(f"Power BI CSV export written to {dashboard_export}")
    for r in rule_results:
        status = "PASS" if r["success"] else "FAIL"
        print(f"  Rule {r['rule_id']} ({r['name']}): {status}")
    print(f"Report written to {report_path}")

    return df, report


if __name__ == "__main__":
    source = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SOURCE
    customers = sys.argv[2] if len(sys.argv) > 2 else None
    export = sys.argv[3] if len(sys.argv) > 3 else None
    run(source, customers_csv=customers, dashboard_export=export)
