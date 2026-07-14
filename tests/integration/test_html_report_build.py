"""Integration test for the consolidated HTML validation report builder."""

import os

import pytest

from pipeline.stages import stage1_ingest, stage2_transform, stage3_serve
from validation import build_html_report

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GOLDEN_CSV = os.path.join(PROJECT_ROOT, "data", "tests", "golden_dataset.csv")


@pytest.fixture
def isolated_report(tmp_path, monkeypatch):
    monkeypatch.setattr(stage1_ingest, "BRONZE_DB", str(tmp_path / "bronze.duckdb"))
    monkeypatch.setattr(stage2_transform, "SILVER_DB", str(tmp_path / "silver.duckdb"))
    monkeypatch.setattr(stage3_serve, "GOLD_DB", str(tmp_path / "gold.duckdb"))
    monkeypatch.setattr(stage3_serve, "DASHBOARD_EXPORT", str(tmp_path / "gold_sales.csv"))
    monkeypatch.setattr(stage1_ingest, "REPORT_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(stage2_transform, "REPORT_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(stage3_serve, "REPORT_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(build_html_report, "REPORT_DIR", str(tmp_path / "reports"))
    return tmp_path


class TestBuildHtmlReport:
    def test_writes_html_report_covering_all_12_rules(self, isolated_report):
        from datetime import date
        report_path = build_html_report.build(GOLDEN_CSV, reference_date=date(2026, 7, 11))

        assert os.path.exists(report_path)
        html = open(report_path).read()
        assert html.count("badge pass") == 12
        assert "bronze" in html and "silver" in html and "gold" in html
