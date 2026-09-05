"""Builds/appends a flat validation-summary CSV for Power BI.

Runs the full Bronze -> Silver -> Gold pipeline against a source CSV,
flattens all 12 rule results into rows, and appends them (with a run
timestamp + label) to dashboard/exports/validation_summary.csv. Designed
to be called once per demo scenario (clean run, schema drift, type
mismatch, lineage break) so the accumulated file directly feeds:

- Schema Health   -- filter to stage=bronze, pass/fail by rule
- Transformation Results -- pass/fail breakdown by stage
- Error Trends    -- success=False rows plotted against run_timestamp

Usage:
    python validation/build_dashboard_export.py <source_csv> <run_label>
"""

import os
import sys
from datetime import datetime

import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from pipeline.stages import stage1_ingest, stage2_transform, stage3_serve
from validation.rules.rules import (
    run_bronze_validation,
    run_gold_validation,
    run_silver_validation,
)

CUSTOMERS_CSV = os.path.join(PROJECT_ROOT, "data", "raw", "customers.csv")
SUMMARY_CSV = os.path.join(PROJECT_ROOT, "dashboard", "exports", "validation_summary.csv")


def _flatten(results, run_timestamp, run_label, source_csv):
    rows = []
    for r in results:
        rows.append({
            "run_timestamp": run_timestamp,
            "run_label": run_label,
            "source_csv": os.path.basename(source_csv),
            "rule_id": r["rule_id"],
            "rule_name": r["name"],
            "stage": r["stage"],
            "fault_category": r["fault_category"],
            "success": r["success"],
            "status": "PASS" if r["success"] else "FAIL",
            "details": str(r["details"]) if not r["success"] else "",
        })
    return rows


def build_export(source_csv, run_label, reference_date=None, customers_csv=None, dashboard_export=None):
    """Runs the full pipeline and appends a flattened row per rule to
    dashboard/exports/validation_summary.csv. Returns the combined
    DataFrame written to disk.

    customers_csv/dashboard_export let this be run against a data source
    (e.g. Kaggle-derived) that needs its own matching customer file and
    its own CSV export, without touching the synthetic-data defaults."""
    run_timestamp = datetime.now().isoformat(timespec="seconds")
    customers_csv = customers_csv or CUSTOMERS_CSV

    bronze_df = stage1_ingest.ingest(source_csv)
    bronze_results = run_bronze_validation(bronze_df, source_path=source_csv)
    all_results = list(bronze_results)

    # A Bronze schema fault (e.g. a missing column) can make the Silver
    # join itself raise, not just fail a rule -- exactly as a real DAG
    # would halt rather than run Silver/Gold on data that can't be
    # shaped correctly. Record what ran and stop there.
    try:
        silver_df = stage2_transform.transform(source_csv, customers_csv)
        customer_ids = pd.read_csv(customers_csv)["customer_id"].tolist()
        silver_results = run_silver_validation(silver_df, customer_ids)
        all_results += silver_results

        gold_df = stage3_serve.serve(source_csv, customers_csv, dashboard_export)
        gold_results = run_gold_validation(gold_df, reference_date=reference_date)
        all_results += gold_results
    except Exception as exc:
        print(f"[{run_label}] pipeline halted after Bronze -- Silver/Gold could not run: {exc}")
    rows = _flatten(all_results, run_timestamp, run_label, source_csv)
    new_rows_df = pd.DataFrame(rows)

    os.makedirs(os.path.dirname(SUMMARY_CSV), exist_ok=True)
    if os.path.exists(SUMMARY_CSV):
        existing = pd.read_csv(SUMMARY_CSV)
        combined = pd.concat([existing, new_rows_df], ignore_index=True)
    else:
        combined = new_rows_df
    combined.to_csv(SUMMARY_CSV, index=False)

    passed = sum(1 for r in all_results if r["success"])
    failed = len(all_results) - passed
    print(f"[{run_label}] {source_csv}: {passed} passed, {failed} failed -> appended to {SUMMARY_CSV}")
    return combined


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python validation/build_dashboard_export.py <source_csv> <run_label>")
        sys.exit(1)
    build_export(sys.argv[1], sys.argv[2])
