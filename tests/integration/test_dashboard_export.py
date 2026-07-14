"""Integration test for the Power BI dashboard-summary export builder."""

import os
from datetime import date

import pandas as pd
import pytest

from pipeline.stages import stage1_ingest, stage2_transform, stage3_serve
from validation import build_dashboard_export

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GOLDEN_CSV = os.path.join(PROJECT_ROOT, "data", "tests", "golden_dataset.csv")
MISSING_COLUMN_CSV = os.path.join(PROJECT_ROOT, "data", "tests", "fault_missing_column.csv")
FIXTURE_REFERENCE_DATE = date(2026, 7, 11)


@pytest.fixture
def isolated_export(tmp_path, monkeypatch):
    monkeypatch.setattr(stage1_ingest, "BRONZE_DB", str(tmp_path / "bronze.duckdb"))
    monkeypatch.setattr(stage2_transform, "SILVER_DB", str(tmp_path / "silver.duckdb"))
    monkeypatch.setattr(stage3_serve, "GOLD_DB", str(tmp_path / "gold.duckdb"))
    monkeypatch.setattr(stage3_serve, "DASHBOARD_EXPORT", str(tmp_path / "gold_sales.csv"))
    monkeypatch.setattr(build_dashboard_export, "SUMMARY_CSV", str(tmp_path / "validation_summary.csv"))
    return tmp_path


class TestBuildExport:
    def test_writes_one_row_per_rule_on_first_run(self, isolated_export):
        combined = build_dashboard_export.build_export(
            GOLDEN_CSV, "clean_run", reference_date=FIXTURE_REFERENCE_DATE
        )
        assert len(combined) == 12
        assert set(combined["status"]) == {"PASS"}
        assert os.path.exists(build_dashboard_export.SUMMARY_CSV)

    def test_appends_across_multiple_runs(self, isolated_export):
        build_dashboard_export.build_export(GOLDEN_CSV, "clean_run", reference_date=FIXTURE_REFERENCE_DATE)
        combined = build_dashboard_export.build_export(MISSING_COLUMN_CSV, "schema_drift")

        assert set(combined["run_label"]) == {"clean_run", "schema_drift"}
        assert len(combined) == 12 + 5  # clean run: 12 rules; schema drift halts after Bronze's 5

    def test_halts_after_bronze_when_downstream_stages_error(self, isolated_export):
        combined = build_dashboard_export.build_export(MISSING_COLUMN_CSV, "schema_drift")
        assert set(combined["stage"]) == {"bronze"}
        assert len(combined) == 5
