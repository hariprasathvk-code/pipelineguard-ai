"""Unit tests for all 12 Bronze + Silver + Gold Great Expectations rules.

Each rule is tested with both a clean (must pass) and a faulty (must fail)
input, per the Week 5/11 QA activity in the proposal. Golden dataset is the
zero-false-positive anchor; fault_dataset.csv and the small rule-specific
fixtures are the known-fault anchors.
"""

import os
from datetime import date, timedelta

import pandas as pd
import pytest

from validation.rules.rules import (
    MIN_ROW_COUNT,
    rule_1_null_check,
    rule_2_schema_existence,
    rule_3_type_validation,
    rule_4_row_count_threshold,
    rule_5_format_check,
    rule_6_value_range_check,
    rule_7_referential_integrity,
    rule_8_transformation_correctness,
    rule_9_duplicate_detection,
    rule_10_output_schema_match,
    rule_11_completeness_check,
    rule_12_freshness_check,
    run_bronze_validation,
    run_silver_validation,
    run_gold_validation,
    _get_batch,
)

# Anchor date the QA fixtures were generated relative to (see
# data/generate_datasets.py TODAY) — pinned here so freshness tests stay
# deterministic regardless of when they're actually run.
FIXTURE_REFERENCE_DATE = date(2026, 7, 11)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RAW_DIR = os.path.join(PROJECT_ROOT, "data", "raw")
TESTS_DIR = os.path.join(PROJECT_ROOT, "data", "tests")


@pytest.fixture(scope="module")
def golden_df():
    return pd.read_csv(os.path.join(TESTS_DIR, "golden_dataset.csv"))


@pytest.fixture(scope="module")
def fault_df():
    return pd.read_csv(os.path.join(TESTS_DIR, "fault_dataset.csv"))


@pytest.fixture(scope="module")
def missing_column_df():
    return pd.read_csv(os.path.join(TESTS_DIR, "fault_missing_column.csv"))


@pytest.fixture(scope="module")
def low_row_count_df():
    return pd.read_csv(os.path.join(TESTS_DIR, "fault_low_row_count.csv"))


@pytest.fixture(scope="module")
def transform_mismatch_df():
    return pd.read_csv(os.path.join(TESTS_DIR, "fault_transform_mismatch.csv"))


@pytest.fixture(scope="module")
def customer_ids():
    return pd.read_csv(os.path.join(RAW_DIR, "customers.csv"))["customer_id"].tolist()


@pytest.fixture(scope="module")
def golden_silver_df(golden_df):
    df = golden_df.copy()
    df["total_amount"] = (df["quantity"] * df["unit_price"]).round(2)
    return df


@pytest.fixture(scope="module")
def golden_gold_df(golden_silver_df):
    df = golden_silver_df.copy()
    df["customer_name"] = df["customer_id"].apply(lambda cid: f"Customer_{cid:04d}")
    return df


@pytest.fixture(scope="module")
def gold_schema_mismatch_df():
    return pd.read_csv(os.path.join(TESTS_DIR, "fault_gold_schema_mismatch.csv"))


@pytest.fixture(scope="module")
def gold_incomplete_df():
    return pd.read_csv(os.path.join(TESTS_DIR, "fault_gold_incomplete.csv"))


def fault_row(fault_df, rule_id):
    """Isolates the single embedded-fault row for a given rule so the
    other rules' faults in the same 20-row file don't interfere."""
    match = fault_df[fault_df["expected_fault_rule"] == rule_id]
    assert len(match) == 1, f"expected exactly one row for rule {rule_id}"
    return match


class TestRule1NullCheck:
    def test_passes_on_golden(self, golden_df):
        batch = _get_batch(golden_df, "t1")
        result = rule_1_null_check(batch)
        assert result["success"] is True

    def test_fails_on_null_quantity(self, fault_df):
        row = fault_row(fault_df, 1)
        batch = _get_batch(row, "t1f")
        result = rule_1_null_check(batch)
        assert result["success"] is False
        assert "quantity" in result["details"]


class TestRule2SchemaExistence:
    def test_passes_on_golden(self, golden_df):
        batch = _get_batch(golden_df, "t2")
        result = rule_2_schema_existence(batch)
        assert result["success"] is True

    def test_fails_on_missing_column(self, missing_column_df):
        batch = _get_batch(missing_column_df, "t2f")
        result = rule_2_schema_existence(batch)
        assert result["success"] is False


class TestRule3TypeValidation:
    def test_passes_on_golden(self, golden_df):
        result = rule_3_type_validation(golden_df)
        assert result["success"] is True

    def test_fails_on_non_numeric_unit_price(self, fault_df):
        row = fault_row(fault_df, 3)
        result = rule_3_type_validation(row)
        assert result["success"] is False
        assert "unit_price" in result["details"]


class TestRule4RowCountThreshold:
    def test_passes_on_golden(self, golden_df):
        assert len(golden_df) >= MIN_ROW_COUNT
        batch = _get_batch(golden_df, "t4")
        result = rule_4_row_count_threshold(batch)
        assert result["success"] is True

    def test_fails_on_low_row_count(self, low_row_count_df):
        assert len(low_row_count_df) < MIN_ROW_COUNT
        batch = _get_batch(low_row_count_df, "t4f")
        result = rule_4_row_count_threshold(batch)
        assert result["success"] is False

    def test_fails_with_source_path_recorded(self, low_row_count_df):
        batch = _get_batch(low_row_count_df, "t4sp")
        result = rule_4_row_count_threshold(batch, source_path="data/tests/fault_low_row_count.csv")
        assert result["success"] is False
        assert result["details"]["source_path"] == "data/tests/fault_low_row_count.csv"

class TestRule5FormatCheck:
    def test_passes_on_golden(self, golden_df):
        batch = _get_batch(golden_df, "t5")
        result = rule_5_format_check(batch)
        assert result["success"] is True

    def test_fails_on_bad_date_format(self, fault_df):
        row = fault_row(fault_df, 5)
        batch = _get_batch(row, "t5f")
        result = rule_5_format_check(batch)
        assert result["success"] is False


class TestRunBronzeValidation:
    def test_golden_dataset_has_zero_failures(self, golden_df):
        results = run_bronze_validation(golden_df)
        assert len(results) == 5
        failed = [r for r in results if not r["success"]]
        assert failed == [], f"golden dataset should have 0 failures, got: {failed}"


class TestRule6ValueRangeCheck:
    def test_passes_on_golden(self, golden_df):
        batch = _get_batch(golden_df, "t6")
        result = rule_6_value_range_check(batch)
        assert result["success"] is True

    def test_fails_on_impossible_age(self, fault_df):
        row = fault_row(fault_df, 6)
        batch = _get_batch(row, "t6f")
        result = rule_6_value_range_check(batch)
        assert result["success"] is False
        assert "customer_age" in result["details"]


class TestRule7ReferentialIntegrity:
    def test_passes_on_golden(self, golden_df, customer_ids):
        batch = _get_batch(golden_df, "t7")
        result = rule_7_referential_integrity(batch, customer_ids)
        assert result["success"] is True

    def test_fails_on_unknown_customer_id(self, fault_df, customer_ids):
        row = fault_row(fault_df, 7)
        batch = _get_batch(row, "t7f")
        result = rule_7_referential_integrity(batch, customer_ids)
        assert result["success"] is False


class TestRule8TransformationCorrectness:
    def test_passes_on_golden(self, golden_silver_df):
        result = rule_8_transformation_correctness(golden_silver_df)
        assert result["success"] is True

    def test_fails_on_wrong_total_amount(self, transform_mismatch_df):
        result = rule_8_transformation_correctness(transform_mismatch_df)
        assert result["success"] is False
        assert "total_amount" in result["details"]


class TestRule9DuplicateDetection:
    def test_passes_on_golden(self, golden_df):
        batch = _get_batch(golden_df, "t9")
        result = rule_9_duplicate_detection(batch)
        assert result["success"] is True

    def test_fails_on_duplicate_order_id(self, fault_df):
        dup_id = fault_row(fault_df, 9)["order_id"].iloc[0]
        pair = fault_df[fault_df["order_id"] == dup_id]
        assert len(pair) == 2
        batch = _get_batch(pair, "t9f")
        result = rule_9_duplicate_detection(batch)
        assert result["success"] is False


class TestRunSilverValidation:
    def test_golden_dataset_has_zero_failures(self, golden_silver_df, customer_ids):
        results = run_silver_validation(golden_silver_df, customer_ids)
        assert len(results) == 4
        failed = [r for r in results if not r["success"]]
        assert failed == [], f"golden dataset should have 0 failures, got: {failed}"


class TestRule10OutputSchemaMatch:
    def test_passes_on_golden(self, golden_gold_df):
        batch = _get_batch(golden_gold_df, "t10")
        result = rule_10_output_schema_match(batch)
        assert result["success"] is True

    def test_fails_on_missing_total_amount(self, gold_schema_mismatch_df):
        batch = _get_batch(gold_schema_mismatch_df, "t10f")
        result = rule_10_output_schema_match(batch)
        assert result["success"] is False


class TestRule11CompletenessCheck:
    def test_passes_on_golden(self, golden_gold_df):
        batch = _get_batch(golden_gold_df, "t11")
        result = rule_11_completeness_check(batch)
        assert result["success"] is True

    def test_fails_on_null_total_amount(self, gold_incomplete_df):
        batch = _get_batch(gold_incomplete_df, "t11f")
        result = rule_11_completeness_check(batch)
        assert result["success"] is False
        assert "total_amount" in result["details"]


class TestRule12FreshnessCheck:
    def test_passes_on_golden(self, golden_gold_df):
        result = rule_12_freshness_check(golden_gold_df, reference_date=FIXTURE_REFERENCE_DATE)
        assert result["success"] is True

    def test_fails_on_stale_order_date(self, fault_df):
        row = fault_row(fault_df, 12)
        result = rule_12_freshness_check(row, reference_date=FIXTURE_REFERENCE_DATE)
        assert result["success"] is False
        assert "order_date" in result["details"]
        assert result["details"]["order_date"]["diagnostics"][0]["direction"] == "stale"

    def test_fails_on_future_dated_order_date(self, golden_gold_df):
        df = golden_gold_df.copy()
        # 30 days beyond the reference date — forward-dated records are still
        # a freshness violation (the pipeline shouldn't be receiving them).
        df.loc[df.index[0], "order_date"] = str(FIXTURE_REFERENCE_DATE + timedelta(days=30))
        result = rule_12_freshness_check(df, reference_date=FIXTURE_REFERENCE_DATE)
        assert result["success"] is False
        assert result["details"]["order_date"]["diagnostics"][0]["direction"] == "future"

    def test_fails_on_unparseable_order_date(self, golden_gold_df):
        df = golden_gold_df.copy()
        df.loc[df.index[0], "order_date"] = "not-a-date"
        result = rule_12_freshness_check(df, reference_date=FIXTURE_REFERENCE_DATE)
        assert result["success"] is False
        assert result["details"]["order_date"]["diagnostics"][0]["direction"] == "unparseable"


class TestRunGoldValidation:
    def test_golden_dataset_has_zero_failures(self, golden_gold_df):
        results = run_gold_validation(golden_gold_df, reference_date=FIXTURE_REFERENCE_DATE)
        assert len(results) == 3
        failed = [r for r in results if not r["success"]]
        assert failed == [], f"golden dataset should have 0 failures, got: {failed}"
