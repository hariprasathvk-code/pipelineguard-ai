"""Great Expectations validation rules.

All 12 rules are implemented: Bronze (1-5), Silver (6-9), Gold (10-12).
"""

from datetime import datetime

import great_expectations as gx
import pandas as pd

REQUIRED_COLUMNS = [
    "order_id", "customer_id", "customer_age", "product", "category",
    "quantity", "unit_price", "order_date", "region",
]

NOT_NULL_COLUMNS = ["order_id", "customer_id", "customer_age", "quantity", "unit_price", "order_date"]

COLUMN_TYPES = {
    "customer_age": "int",
    "quantity": "int",
    "unit_price": "float",
}
# order_id / customer_id are deliberately excluded: they're identifiers, not
# numeric measures. Our synthetic dataset happens to use numeric IDs, but
# real-world IDs are routinely alphanumeric (Kaggle's Superstore data uses
# "CA-2024-100001" / "CG-12520") -- checking them for numeric-ness produced
# false positives on every row of real data. Rule 2 (schema existence) and
# Rule 1 (null check) already cover what actually matters for these fields.

MIN_ROW_COUNT = 10
DATE_FORMAT = "%Y-%m-%d"

VALUE_RANGES = {
    "customer_age": (0, 120),
    "quantity": (1, 1000),
    "unit_price": (0.01, 100000),
}
TRANSFORM_TOLERANCE = 0.01

GOLD_COLUMNS = [
    "order_id", "customer_id", "customer_name", "customer_age", "product",
    "category", "quantity", "unit_price", "total_amount", "order_date", "region",
]
GOLD_NOT_NULL_COLUMNS = ["order_id", "customer_id", "total_amount", "order_date"]
FRESHNESS_THRESHOLD_DAYS = 120


def _get_batch(df, name):
    context = gx.get_context(mode="ephemeral")
    source = context.data_sources.add_pandas(f"{name}_src")
    asset = source.add_dataframe_asset(f"{name}_asset")
    batch_def = asset.add_batch_definition_whole_dataframe(f"{name}_def")
    return batch_def.get_batch(batch_parameters={"dataframe": df})


def _rule(rule_id, name, stage, fault_category, success, details):
    return {
        "rule_id": rule_id,
        "name": name,
        "stage": stage,
        "fault_category": fault_category,
        "success": bool(success),
        "details": details,
    }


def rule_1_null_check(batch):
    """Rule 1 — required columns must not contain nulls."""
    failures = {}
    for col in NOT_NULL_COLUMNS:
        exp = gx.expectations.ExpectColumnValuesToNotBeNull(column=col)
        result = batch.validate(exp)
        if not result.success:
            failures[col] = result.result
    return _rule(1, "null_check", "bronze", "data_type_error", not failures, failures)


def rule_2_schema_existence(batch):
    """Rule 2 — all required columns must be present."""
    exp = gx.expectations.ExpectTableColumnsToMatchSet(column_set=REQUIRED_COLUMNS)
    result = batch.validate(exp)
    return _rule(2, "schema_existence", "bronze", "schema_mismatch", result.success, result.result)


def rule_3_type_validation(df):
    """Rule 3 — numeric columns must contain values that coerce to a number.

    Uses direct pandas coercion instead of GE's ExpectColumnValuesToBeOfType:
    a single non-numeric value in a CSV column collapses the whole column's
    inferred dtype to object/VARCHAR, which would make a dtype-based check
    flag every row instead of just the offending one.
    """
    failures = {}
    for col in COLUMN_TYPES:
        coerced = pd.to_numeric(df[col], errors="coerce")
        bad = coerced.isna() & df[col].notna() & (df[col].astype(str) != "")
        if bad.any():
            failures[col] = {
                "bad_rows": df.index[bad].tolist(),
                "bad_values": df.loc[bad, col].tolist(),
            }
    return _rule(3, "type_validation", "bronze", "data_type_error", not failures, failures)


def rule_4_row_count_threshold(batch, source_path=None):
    """Rule 4 — batch must contain at least MIN_ROW_COUNT rows.

    On failure the details carry enough context for a fix narrative to
    reason about the *actual* shortfall (expected vs actual count, how many
    rows are missing, which source produced the sparse batch) instead of
    guessing at storage-layer causes.
    """
    exp = gx.expectations.ExpectTableRowCountToBeBetween(min_value=MIN_ROW_COUNT)
    result = batch.validate(exp)

    details = dict(result.result)  # keep GE's original {'observed_value': N}
    actual = result.result.get("observed_value")
    details["expected_count"] = MIN_ROW_COUNT
    details["expected_comparison"] = f"row_count >= {MIN_ROW_COUNT} (configured minimum)"
    details["actual_count"] = actual
    if actual is not None:
        details["rows_missing"] = max(MIN_ROW_COUNT - actual, 0)
    if source_path is not None:
        details["source_path"] = str(source_path)

    return _rule(4, "row_count_threshold", "bronze", "lineage_break", result.success, details)


def rule_5_format_check(batch):
    """Rule 5 — order_date must match YYYY-MM-DD."""
    exp = gx.expectations.ExpectColumnValuesToMatchStrftimeFormat(
        column="order_date", strftime_format=DATE_FORMAT
    )
    result = batch.validate(exp)
    return _rule(5, "format_check", "bronze", "data_type_error", result.success, result.result)


def run_bronze_validation(df, source_path=None):
    """Runs all 5 Bronze rules against a DataFrame, returns a list of rule results.

    source_path (when the caller knows it) is threaded into rule 4 so a
    low-row-count failure names the source that produced the sparse batch.
    """
    batch = _get_batch(df, "bronze")
    return [
        rule_1_null_check(batch),
        rule_2_schema_existence(batch),
        rule_3_type_validation(df),
        rule_4_row_count_threshold(batch, source_path=source_path),
        rule_5_format_check(batch),
    ]


def rule_6_value_range_check(batch):
    """Rule 6 — customer_age, quantity, and unit_price must fall within
    plausible business bounds."""
    failures = {}
    for col, (min_value, max_value) in VALUE_RANGES.items():
        exp = gx.expectations.ExpectColumnValuesToBeBetween(
            column=col, min_value=min_value, max_value=max_value
        )
        result = batch.validate(exp)
        if not result.success:
            failures[col] = result.result
    return _rule(6, "value_range_check", "silver", "data_type_error", not failures, failures)


def rule_7_referential_integrity(batch, valid_customer_ids):
    """Rule 7 — every customer_id must exist in the customers dimension."""
    exp = gx.expectations.ExpectColumnValuesToBeInSet(
        column="customer_id", value_set=list(valid_customer_ids)
    )
    result = batch.validate(exp)
    return _rule(7, "referential_integrity", "silver", "schema_mismatch", result.success, result.result)


def rule_8_transformation_correctness(df):
    """Rule 8 — total_amount must equal quantity * unit_price.

    Uses a direct pandas comparison with a small float tolerance rather than
    GE's ExpectColumnPairValuesToBeEqual, since quantity * unit_price
    involves floating-point rounding and a strict equality check would
    produce false positives on correctly-computed values.
    """
    quantity = pd.to_numeric(df["quantity"], errors="coerce")
    unit_price = pd.to_numeric(df["unit_price"], errors="coerce")
    total_amount = pd.to_numeric(df["total_amount"], errors="coerce")
    expected = (quantity * unit_price).round(2)
    diff = (total_amount - expected).abs()
    bad = diff.isna() | (diff > TRANSFORM_TOLERANCE)
    failures = {}
    if bad.any():
        failures["total_amount"] = {
            "bad_rows": df.index[bad].tolist(),
            "actual": df.loc[bad, "total_amount"].tolist(),
            "expected": expected[bad].tolist(),
        }
    return _rule(8, "transformation_correctness", "silver", "schema_mismatch", not failures, failures)


def rule_9_duplicate_detection(batch):
    """Rule 9 — no duplicate (order_id, product) line items.

    Checks the (order_id, product) pair rather than order_id alone: a
    single order legitimately spans multiple rows in real order data (one
    row per product), so order_id repeats by design. What's actually a
    data-quality problem is the same product appearing twice within the
    same order.
    """
    exp = gx.expectations.ExpectCompoundColumnsToBeUnique(column_list=["order_id", "product"])
    result = batch.validate(exp)
    return _rule(9, "duplicate_detection", "silver", "data_type_error", result.success, result.result)


def run_silver_validation(df, valid_customer_ids):
    """Runs all 4 Silver rules against a transformed DataFrame (must already
    have total_amount computed), returns a list of rule results."""
    batch = _get_batch(df, "silver")
    return [
        rule_6_value_range_check(batch),
        rule_7_referential_integrity(batch, valid_customer_ids),
        rule_8_transformation_correctness(df),
        rule_9_duplicate_detection(batch),
    ]


def rule_10_output_schema_match(batch):
    """Rule 10 — served Gold output must match the expected column set."""
    exp = gx.expectations.ExpectTableColumnsToMatchSet(column_set=GOLD_COLUMNS)
    result = batch.validate(exp)
    return _rule(10, "output_schema_match", "gold", "schema_mismatch", result.success, result.result)


def rule_11_completeness_check(batch):
    """Rule 11 — critical output fields must never be null in served records."""
    failures = {}
    for col in GOLD_NOT_NULL_COLUMNS:
        exp = gx.expectations.ExpectColumnValuesToNotBeNull(column=col)
        result = batch.validate(exp)
        if not result.success:
            failures[col] = result.result
    return _rule(11, "completeness_check", "gold", "lineage_break", not failures, failures)


def rule_12_freshness_check(df, reference_date=None):
    """Rule 12 — order_date must be within FRESHNESS_THRESHOLD_DAYS of
    reference_date (defaults to today).

    Uses a direct pandas datediff instead of a GE expectation: freshness is
    inherently relative to "now" at validation time, not a static bound a
    fitted expectation config can hold.
    """
    reference_date = reference_date or datetime.now().date()
    parsed = pd.to_datetime(df["order_date"], errors="coerce")
    age_days = (pd.Timestamp(reference_date) - parsed).dt.days
    bad = age_days.isna() | (age_days > FRESHNESS_THRESHOLD_DAYS) | (age_days < 0)
    failures = {}
    if bad.any():
        # Per-row reasoning so a fix narrative knows *why* each date failed
        # (too old vs. dated in the future vs. unparseable) instead of
        # guessing at the direction from a bare value.
        diagnostics = []
        for idx in df.index[bad]:
            a = age_days.loc[idx]
            if pd.isna(a):
                direction, days_ago = "unparseable", None
            elif a < 0:
                direction, days_ago = "future", int(a)
            else:
                direction, days_ago = "stale", int(a)
            diagnostics.append({
                "row": int(idx),
                "value": df.loc[idx, "order_date"],
                "days_ago": days_ago,
                "direction": direction,
            })
        failures["order_date"] = {
            "bad_rows": df.index[bad].tolist(),
            "bad_values": df.loc[bad, "order_date"].tolist(),
            "threshold_days": FRESHNESS_THRESHOLD_DAYS,
            "reference_date": str(reference_date),
            "diagnostics": diagnostics,
        }
    return _rule(12, "freshness_check", "gold", "lineage_break", not failures, failures)


def run_gold_validation(df, reference_date=None):
    """Runs all 3 Gold rules against the served DataFrame, returns a list
    of rule results."""
    batch = _get_batch(df, "gold")
    return [
        rule_10_output_schema_match(batch),
        rule_11_completeness_check(batch),
        rule_12_freshness_check(df, reference_date=reference_date),
    ]
