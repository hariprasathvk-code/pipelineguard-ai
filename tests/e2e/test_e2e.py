"""End-to-end fault scenarios (Week 13/15 QA deliverable).

The 3 canonical demo scenarios from the proposal's Expected Deliverable
section: inject fault -> GE detects -> LangChain chains -> Groq
classifies -> Gemini narrates -> narrative self-scored.

These make LIVE calls to Gemini and Groq (real API quota, several
seconds each). Not part of the fast unit/integration loop -- run
explicitly:

    python -m pytest tests/e2e -v

Airflow isn't wired up yet (Docker/WSL2 pending), so these call the
pipeline stage functions directly in sequence, which is what an Airflow
DAG would trigger anyway.
"""

import os
from datetime import date

import pandas as pd
import pytest

from pipeline.stages import stage1_ingest, stage2_transform, stage3_serve
from validation.rules.rules import run_bronze_validation, run_silver_validation
from ai.compound_chain import build_fault_chain, run_compound_chain
from ai.prompts import groq_prompts
from ai.narrative_engine import generate_fix_narrative
from ai.prompts.gemini_prompts import score_narrative

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GOLDEN_CSV = os.path.join(PROJECT_ROOT, "data", "tests", "golden_dataset.csv")
MISSING_COLUMN_CSV = os.path.join(PROJECT_ROOT, "data", "tests", "fault_missing_column.csv")
LOW_ROW_COUNT_CSV = os.path.join(PROJECT_ROOT, "data", "tests", "fault_low_row_count.csv")
CUSTOMERS_CSV = os.path.join(PROJECT_ROOT, "data", "raw", "customers.csv")
FIXTURE_REFERENCE_DATE = date(2026, 7, 11)

pytestmark = pytest.mark.e2e


@pytest.fixture
def isolated_dbs(tmp_path, monkeypatch):
    monkeypatch.setattr(stage1_ingest, "BRONZE_DB", str(tmp_path / "bronze.duckdb"))
    monkeypatch.setattr(stage2_transform, "SILVER_DB", str(tmp_path / "silver.duckdb"))
    monkeypatch.setattr(stage3_serve, "GOLD_DB", str(tmp_path / "gold.duckdb"))
    monkeypatch.setattr(stage3_serve, "DASHBOARD_EXPORT", str(tmp_path / "gold_sales.csv"))
    return tmp_path


@pytest.fixture
def customer_ids():
    return pd.read_csv(CUSTOMERS_CSV)["customer_id"].tolist()


class TestScenario1SchemaDrift:
    """Rename/drop a required column -> Rule 2 detects it at Bronze ->
    Gemini writes a fix narrative, self-scored >= 4/5."""

    def test_schema_drift_produces_a_high_quality_narrative(self, isolated_dbs):
        df = stage1_ingest.ingest(MISSING_COLUMN_CSV)
        results = run_bronze_validation(df)
        schema_failure = next(r for r in results if r["rule_id"] == 2)
        assert schema_failure["success"] is False

        narrative, source = generate_fix_narrative(schema_failure)
        assert len(narrative) > 0

        score, gaps = score_narrative(narrative)
        assert score is not None
        assert score >= 4, f"narrative scored {score}/5, gaps: {gaps}"


class TestScenario2DataTypeMismatch:
    """A non-numeric unit_price breaks Bronze type validation AND the
    Silver transformation that depends on it -- one root cause, two rule
    failures. Groq classifies in <1s; the compound chain must recognize
    it as one cause, not two."""

    @pytest.fixture
    def type_fault_csv(self, tmp_path):
        df = pd.read_csv(GOLDEN_CSV)
        df["unit_price"] = df["unit_price"].astype(object)
        df.loc[0, "unit_price"] = "expensive"
        path = tmp_path / "type_fault.csv"
        df.to_csv(path, index=False)
        return str(path)

    def test_groq_classifies_under_one_second(self, isolated_dbs, type_fault_csv):
        df = stage1_ingest.ingest(type_fault_csv)
        results = run_bronze_validation(df)
        type_failure = next(r for r in results if r["rule_id"] == 3)
        assert type_failure["success"] is False

        classification = groq_prompts.classify_fault(type_failure)
        assert classification["elapsed_seconds"] < 1.0

    def test_compound_chain_links_bronze_and_silver_failures(self, isolated_dbs, type_fault_csv, customer_ids):
        bronze_df = stage1_ingest.ingest(type_fault_csv)
        bronze_results = run_bronze_validation(bronze_df)

        silver_df = stage2_transform.transform(type_fault_csv)
        silver_results = run_silver_validation(silver_df, customer_ids)

        chain = build_fault_chain(bronze_results, silver_results)
        stages_in_chain = {r["stage"] for r in chain}
        assert "bronze" in stages_in_chain
        assert "silver" in stages_in_chain

        classification, narrative = run_compound_chain(chain)
        assert "bronze" in classification.lower()
        assert len(narrative) > 0


class TestScenario3LineageBreak:
    """Bronze ingestion collapses to far fewer rows than expected -> Rule
    4 fires -> Groq traces the lineage origin -> Gemini narrates."""

    def test_lineage_break_produces_a_high_quality_narrative(self, isolated_dbs):
        df = stage1_ingest.ingest(LOW_ROW_COUNT_CSV)
        results = run_bronze_validation(df)
        row_count_failure = next(r for r in results if r["rule_id"] == 4)
        assert row_count_failure["success"] is False

        classification = groq_prompts.classify_fault(row_count_failure)
        assert classification["elapsed_seconds"] < 1.0

        narrative, source = generate_fix_narrative(row_count_failure)
        score, gaps = score_narrative(narrative)
        assert score is not None
        assert score >= 4, f"narrative scored {score}/5, gaps: {gaps}"


class TestFullQASuite:
    """Golden dataset must produce zero false positives, fault dataset
    must produce 100% detection -- the proposal's headline QA claim."""

    def test_golden_dataset_zero_false_positives(self, isolated_dbs, customer_ids):
        bronze_df = stage1_ingest.ingest(GOLDEN_CSV)
        bronze_results = run_bronze_validation(bronze_df)

        silver_df = stage2_transform.transform(GOLDEN_CSV)
        silver_results = run_silver_validation(silver_df, customer_ids)

        gold_df = stage3_serve.serve(GOLDEN_CSV)
        from validation.rules.rules import run_gold_validation
        gold_results = run_gold_validation(gold_df, reference_date=FIXTURE_REFERENCE_DATE)

        all_results = bronze_results + silver_results + gold_results
        failed = [r for r in all_results if not r["success"]]
        assert failed == [], f"golden dataset should have 0 failures, got: {failed}"

    def test_fault_dataset_100_percent_detection(self, isolated_dbs):
        fault_csv = os.path.join(PROJECT_ROOT, "data", "tests", "fault_dataset.csv")
        df = pd.read_csv(fault_csv)
        expected_faulty_rules = set(
            int(r) for r in df.loc[df["expected_fault_rule"].notna(), "expected_fault_rule"]
        )

        bronze_df = stage1_ingest.ingest(fault_csv)
        bronze_results = run_bronze_validation(bronze_df)
        detected = {r["rule_id"] for r in bronze_results if not r["success"]}

        bronze_expected = expected_faulty_rules & {1, 2, 3, 4, 5}
        missed = bronze_expected - detected
        assert missed == set(), f"Bronze rules {missed} should have fired but didn't"
