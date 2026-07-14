"""Integration tests for the Bronze -> Silver -> Gold pipeline stage
boundaries.

Verifies that data flows correctly across stage boundaries: DuckDB tables
persist, computed columns are correct, and validation rules fire at each
boundary. Uses monkeypatched, tmp_path-isolated DB/export paths so these
never touch the real data/bronze|silver|gold artifacts.
"""

import os
from datetime import date

import duckdb
import pandas as pd
import pytest

from pipeline.stages import stage1_ingest, stage2_transform, stage3_serve
from validation.rules.rules import (
    run_bronze_validation,
    run_gold_validation,
    run_silver_validation,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GOLDEN_CSV = os.path.join(PROJECT_ROOT, "data", "tests", "golden_dataset.csv")
FAULTY_CSV = os.path.join(PROJECT_ROOT, "data", "raw", "sales_data_faulty.csv")
CUSTOMERS_CSV = os.path.join(PROJECT_ROOT, "data", "raw", "customers.csv")
FIXTURE_REFERENCE_DATE = date(2026, 7, 11)


@pytest.fixture
def isolated_dbs(tmp_path, monkeypatch):
    """Redirects all stage DB/export/report paths into a pytest tmp_path
    so tests never touch the real data/bronze|silver|gold or
    validation/reports artifacts."""
    monkeypatch.setattr(stage1_ingest, "BRONZE_DB", str(tmp_path / "bronze.duckdb"))
    monkeypatch.setattr(stage2_transform, "SILVER_DB", str(tmp_path / "silver.duckdb"))
    monkeypatch.setattr(stage3_serve, "GOLD_DB", str(tmp_path / "gold.duckdb"))
    monkeypatch.setattr(stage3_serve, "DASHBOARD_EXPORT", str(tmp_path / "gold_sales.csv"))
    monkeypatch.setattr(stage1_ingest, "REPORT_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(stage2_transform, "REPORT_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(stage3_serve, "REPORT_DIR", str(tmp_path / "reports"))
    return tmp_path


@pytest.fixture
def customer_ids():
    return pd.read_csv(CUSTOMERS_CSV)["customer_id"].tolist()


class TestBronzeBoundary:
    def test_ingest_persists_table_matching_source_row_count(self, isolated_dbs):
        df = stage1_ingest.ingest(GOLDEN_CSV)
        assert len(df) == 50

        con = duckdb.connect(stage1_ingest.BRONZE_DB)
        persisted = con.execute("SELECT COUNT(*) FROM bronze_sales").fetchone()[0]
        con.close()
        assert persisted == 50

    def test_bronze_rules_fire_at_boundary(self, isolated_dbs):
        df = stage1_ingest.ingest(FAULTY_CSV)
        results = run_bronze_validation(df)
        failed_ids = {r["rule_id"] for r in results if not r["success"]}
        assert failed_ids, "messy demo data must trip at least one Bronze rule"


class TestSilverBoundary:
    def test_transform_joins_customer_name_and_computes_total(self, isolated_dbs):
        df = stage2_transform.transform(GOLDEN_CSV)
        assert len(df) == 50
        assert "customer_name" in df.columns
        assert "total_amount" in df.columns
        assert df["customer_name"].notna().all()

        expected = (df["quantity"] * df["unit_price"]).round(2)
        assert (df["total_amount"] == expected).all()

    def test_silver_persists_downstream_of_bronze(self, isolated_dbs):
        stage2_transform.transform(GOLDEN_CSV)
        assert os.path.exists(stage1_ingest.BRONZE_DB)
        assert os.path.exists(stage2_transform.SILVER_DB)

    def test_silver_rules_fire_at_boundary(self, isolated_dbs, customer_ids):
        df = stage2_transform.transform(FAULTY_CSV)
        results = run_silver_validation(df, customer_ids)
        failed_ids = {r["rule_id"] for r in results if not r["success"]}
        assert failed_ids, "messy demo data must trip at least one Silver rule"


class TestGoldBoundary:
    def test_serve_exports_csv_for_power_bi(self, isolated_dbs):
        df = stage3_serve.serve(GOLDEN_CSV)
        assert len(df) == 50
        assert os.path.exists(stage3_serve.DASHBOARD_EXPORT)

        exported = pd.read_csv(stage3_serve.DASHBOARD_EXPORT)
        assert len(exported) == 50
        assert list(exported.columns) == list(df.columns)

    def test_gold_persists_downstream_of_silver_and_bronze(self, isolated_dbs):
        stage3_serve.serve(GOLDEN_CSV)
        assert os.path.exists(stage1_ingest.BRONZE_DB)
        assert os.path.exists(stage2_transform.SILVER_DB)
        assert os.path.exists(stage3_serve.GOLD_DB)

    def test_gold_rules_pass_on_golden_dataset(self, isolated_dbs):
        df = stage3_serve.serve(GOLDEN_CSV)
        results = run_gold_validation(df, reference_date=FIXTURE_REFERENCE_DATE)
        failed = [r for r in results if not r["success"]]
        assert failed == []


class TestFullPipelineChain:
    def test_row_count_preserved_bronze_to_gold(self, isolated_dbs):
        bronze_df = stage1_ingest.ingest(GOLDEN_CSV)
        silver_df = stage2_transform.transform(GOLDEN_CSV)
        gold_df = stage3_serve.serve(GOLDEN_CSV)
        assert len(bronze_df) == len(silver_df) == len(gold_df) == 50

    def test_all_12_rules_pass_end_to_end_on_golden_dataset(self, isolated_dbs, customer_ids):
        bronze_df = stage1_ingest.ingest(GOLDEN_CSV)
        bronze_results = run_bronze_validation(bronze_df)

        silver_df = stage2_transform.transform(GOLDEN_CSV)
        silver_results = run_silver_validation(silver_df, customer_ids)

        gold_df = stage3_serve.serve(GOLDEN_CSV)
        gold_results = run_gold_validation(gold_df, reference_date=FIXTURE_REFERENCE_DATE)

        all_results = bronze_results + silver_results + gold_results
        assert len(all_results) == 12
        failed = [r for r in all_results if not r["success"]]
        assert failed == [], f"expected 0 failures on golden dataset, got: {failed}"


class TestRunWrappersAndReports:
    """Covers the run()/write_report() CLI entry points each stage exposes
    -- these are what `python pipeline/stages/stageN_x.py` actually calls."""

    def test_stage1_run_writes_bronze_report(self, isolated_dbs):
        df, report = stage1_ingest.run(GOLDEN_CSV)
        assert len(df) == 50
        assert report["stage"] == "bronze"
        assert report["rules_failed"] == 0

        report_path = os.path.join(stage1_ingest.REPORT_DIR, "bronze_validation_report.json")
        assert os.path.exists(report_path)

    def test_stage2_run_writes_silver_report(self, isolated_dbs):
        df, report = stage2_transform.run(GOLDEN_CSV)
        assert len(df) == 50
        assert report["stage"] == "silver"
        assert report["rules_failed"] == 0

    def test_stage3_run_writes_gold_report(self, isolated_dbs):
        df, report = stage3_serve.run(GOLDEN_CSV, reference_date=FIXTURE_REFERENCE_DATE)
        assert len(df) == 50
        assert report["stage"] == "gold"
        assert report["rules_failed"] == 0

    def test_stage1_run_reports_failures_on_faulty_data(self, isolated_dbs):
        _, report = stage1_ingest.run(FAULTY_CSV)
        assert report["rules_failed"] > 0
        assert report["rules_passed"] + report["rules_failed"] == 5
