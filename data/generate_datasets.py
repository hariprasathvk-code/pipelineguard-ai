"""Generates all raw and QA fixture CSVs for PipelineGuard AI.

Run once from project root:  python data/generate_datasets.py

Bronze schema (raw, as ingested from the source system):
    order_id, customer_id, customer_age, product, category,
    quantity, unit_price, order_date, region

total_amount is NOT in the raw schema — it is computed in the Silver
transform (quantity * unit_price), so any fault tied to that value
lives in a Silver/Gold-shaped fixture, not the raw ones.

Fault -> rule -> file map (see data/DATA_DICTIONARY.md for the full table):
    Rule 1  null check                 -> fault_dataset.csv (row-level)
    Rule 2  schema/column existence    -> fault_missing_column.csv
    Rule 3  type validation            -> fault_dataset.csv (row-level)
    Rule 4  row count threshold        -> fault_low_row_count.csv
    Rule 5  format check               -> fault_dataset.csv (row-level)
    Rule 6  value range check          -> fault_dataset.csv (row-level)
    Rule 7  referential integrity      -> fault_dataset.csv (row-level)
    Rule 8  transformation correctness -> fault_transform_mismatch.csv
    Rule 9  duplicate detection        -> fault_dataset.csv (row-level)
    Rule 10 output schema match        -> fault_gold_schema_mismatch.csv
    Rule 11 completeness check         -> fault_gold_incomplete.csv
    Rule 12 data freshness check       -> fault_dataset.csv (row-level)
"""

import os
import numpy as np
import pandas as pd
from datetime import date, timedelta

SEED = 42
TODAY = date(2026, 7, 11)

RAW_DIR = os.path.join(os.path.dirname(__file__), "raw")
TESTS_DIR = os.path.join(os.path.dirname(__file__), "tests")

CATEGORY_PRODUCTS = {
    "Electronics": ["Laptop", "Smartphone", "Headphones", "Monitor", "Keyboard"],
    "Grocery": ["Rice 5kg", "Cooking Oil 1L", "Wheat Flour 5kg", "Sugar 1kg", "Tea 250g"],
    "Apparel": ["T-Shirt", "Jeans", "Jacket", "Sneakers", "Cap"],
    "Home": ["Blender", "Vacuum Cleaner", "Bed Sheet Set", "Table Lamp", "Curtains"],
    "Toys": ["Building Blocks", "Remote Car", "Puzzle Set", "Action Figure", "Board Game"],
    "Sports": ["Cricket Bat", "Yoga Mat", "Football", "Dumbbell Set", "Running Shoes"],
    "Books": ["Fiction Novel", "Cookbook", "Biography", "Self-Help Guide", "Children Story"],
}
CATEGORIES = list(CATEGORY_PRODUCTS.keys())
REGIONS = ["North", "South", "East", "West", "Central"]
N_CUSTOMERS = 150


def make_customers(rng):
    rows = []
    for cid in range(1, N_CUSTOMERS + 1):
        since = TODAY - timedelta(days=int(rng.integers(30, 2000)))
        rows.append({
            "customer_id": cid,
            "customer_name": f"Customer_{cid:04d}",
            "region": rng.choice(REGIONS),
            "customer_since_date": since.isoformat(),
        })
    return pd.DataFrame(rows)


def make_clean_rows(rng, n, order_id_start, recent_days=90):
    rows = []
    for i in range(n):
        category = rng.choice(CATEGORIES)
        product = rng.choice(CATEGORY_PRODUCTS[category])
        order_date = TODAY - timedelta(days=int(rng.integers(0, recent_days)))
        rows.append({
            "order_id": order_id_start + i,
            "customer_id": int(rng.integers(1, N_CUSTOMERS + 1)),
            "customer_age": int(rng.integers(18, 81)),
            "product": product,
            "category": category,
            "quantity": int(rng.integers(1, 11)),
            "unit_price": round(float(rng.uniform(5.0, 500.0)), 2),
            "order_date": order_date.isoformat(),
            "region": rng.choice(REGIONS),
        })
    return pd.DataFrame(rows)


def make_sales_data_faulty(rng, n, order_id_start):
    """Realistic messy data for pipeline dev/demo — scattered faults, not
    the precise one-per-rule QA anchor (that's fault_dataset.csv)."""
    df = make_clean_rows(rng, n, order_id_start)

    idx = rng.choice(n, size=int(n * 0.02), replace=False)
    df.loc[idx, "customer_age"] = np.nan

    idx = rng.choice(n, size=int(n * 0.01), replace=False)
    df["quantity"] = df["quantity"].astype(object)
    df.loc[idx, "quantity"] = "N/A"

    idx = rng.choice(n, size=int(n * 0.01), replace=False)
    df.loc[idx, "customer_id"] = 999999

    idx = rng.choice(n, size=int(n * 0.01), replace=False)
    df.loc[idx, "order_date"] = "11/07/2026"

    idx = rng.choice(n, size=int(n * 0.01), replace=False)
    df.loc[idx, "customer_age"] = rng.integers(150, 300, size=len(idx))

    dup_source = rng.choice(n - 1, size=int(n * 0.01), replace=False)
    for i in dup_source:
        df.loc[i + 1, "order_id"] = df.loc[i, "order_id"]

    return df


def make_fault_dataset(rng, order_id_start=400001):
    """20 rows: 7 embedded row-level faults (rules 1,3,5,6,7,9,12) + 13
    clean rows. Rules 2,4,8,10,11 are table/stage-level and live in their
    own small fixtures (see module docstring)."""
    df = make_clean_rows(rng, 20, order_id_start, recent_days=30)
    df["expected_fault_rule"] = ""
    df["expected_fault_type"] = ""

    # Rule 1 — null check: quantity missing
    df["quantity"] = df["quantity"].astype(object)
    df.loc[0, "quantity"] = ""
    df.loc[0, ["expected_fault_rule", "expected_fault_type"]] = ["1", "null_check"]

    # Rule 3 — type validation: unit_price not numeric
    df["unit_price"] = df["unit_price"].astype(object)
    df.loc[1, "unit_price"] = "expensive"
    df.loc[1, ["expected_fault_rule", "expected_fault_type"]] = ["3", "type_validation"]

    # Rule 5 — format check: order_date wrong format (should be YYYY-MM-DD)
    df.loc[2, "order_date"] = "11/07/2026"
    df.loc[2, ["expected_fault_rule", "expected_fault_type"]] = ["5", "format_check"]

    # Rule 6 — value range check: impossible customer_age
    df.loc[3, "customer_age"] = 250
    df.loc[3, ["expected_fault_rule", "expected_fault_type"]] = ["6", "range_check"]

    # Rule 7 — referential integrity: customer_id not in customers.csv
    df.loc[4, "customer_id"] = 999999
    df.loc[4, ["expected_fault_rule", "expected_fault_type"]] = ["7", "referential_integrity"]

    # Rule 9 — duplicate detection: reuse order_id AND product from row 5
    # (matching order_id alone is normal -- one order, multiple products;
    # the real fault is the same product appearing twice in one order)
    df.loc[6, "order_id"] = df.loc[5, "order_id"]
    df.loc[6, "product"] = df.loc[5, "product"]
    df.loc[6, ["expected_fault_rule", "expected_fault_type"]] = ["9", "duplicate_detection"]

    # Rule 12 — data freshness: stale order_date (>1 year old)
    df.loc[7, "order_date"] = "2023-01-01"
    df.loc[7, ["expected_fault_rule", "expected_fault_type"]] = ["12", "freshness_check"]

    df["should_pass"] = df["expected_fault_rule"] == ""
    return df


def make_fault_missing_column(rng):
    """Rule 2 — schema/column existence: 'category' column dropped entirely."""
    df = make_clean_rows(rng, 5, 500001)
    return df.drop(columns=["category"])


def make_fault_low_row_count(rng):
    """Rule 4 — row count threshold: batch far below the expected minimum."""
    return make_clean_rows(rng, 3, 500101)


def make_fault_transform_mismatch(rng):
    """Rule 8 — transformation correctness: Silver-shaped rows where
    total_amount != quantity * unit_price."""
    df = make_clean_rows(rng, 5, 500201)
    df["total_amount"] = (df["quantity"] * df["unit_price"]).round(2)
    df.loc[2, "total_amount"] = round(df.loc[2, "total_amount"] + 500.0, 2)
    return df


GOLD_COLUMNS = [
    "order_id", "customer_id", "customer_name", "customer_age", "product",
    "category", "quantity", "unit_price", "total_amount", "order_date", "region",
]


def _to_gold_shape(df):
    """Adds customer_name + total_amount to a raw-shaped df, matching the
    Silver join + transform that Stage 2/3 actually produce."""
    df = df.copy()
    df["customer_name"] = df["customer_id"].apply(lambda cid: f"Customer_{cid:04d}")
    df["total_amount"] = (df["quantity"] * df["unit_price"]).round(2)
    return df[GOLD_COLUMNS]


def make_fault_gold_schema_mismatch(rng):
    """Rule 10 — output schema match: Gold-shaped output missing the
    required total_amount column."""
    df = _to_gold_shape(make_clean_rows(rng, 5, 500301))
    return df.drop(columns=["total_amount"])


def make_fault_gold_incomplete(rng):
    """Rule 11 — completeness check: Gold row with a null in a field that
    must never be null in the final served output."""
    df = _to_gold_shape(make_clean_rows(rng, 5, 500401))
    df.loc[3, "total_amount"] = np.nan
    return df


def main():
    os.makedirs(RAW_DIR, exist_ok=True)
    os.makedirs(TESTS_DIR, exist_ok=True)
    rng = np.random.default_rng(SEED)

    customers = make_customers(rng)
    customers.to_csv(os.path.join(RAW_DIR, "customers.csv"), index=False)

    sales_data = make_clean_rows(rng, 1000, 100001)
    sales_data.to_csv(os.path.join(RAW_DIR, "sales_data.csv"), index=False)

    sales_data_faulty = make_sales_data_faulty(rng, 1000, 200001)
    sales_data_faulty.to_csv(os.path.join(RAW_DIR, "sales_data_faulty.csv"), index=False)

    golden = make_clean_rows(rng, 50, 300001, recent_days=30)
    golden.to_csv(os.path.join(TESTS_DIR, "golden_dataset.csv"), index=False)

    fault = make_fault_dataset(rng)
    fault.to_csv(os.path.join(TESTS_DIR, "fault_dataset.csv"), index=False)

    make_fault_missing_column(rng).to_csv(os.path.join(TESTS_DIR, "fault_missing_column.csv"), index=False)
    make_fault_low_row_count(rng).to_csv(os.path.join(TESTS_DIR, "fault_low_row_count.csv"), index=False)
    make_fault_transform_mismatch(rng).to_csv(os.path.join(TESTS_DIR, "fault_transform_mismatch.csv"), index=False)
    make_fault_gold_schema_mismatch(rng).to_csv(os.path.join(TESTS_DIR, "fault_gold_schema_mismatch.csv"), index=False)
    make_fault_gold_incomplete(rng).to_csv(os.path.join(TESTS_DIR, "fault_gold_incomplete.csv"), index=False)

    print("Datasets generated:")
    print(f"  {RAW_DIR}\\customers.csv            ({len(customers)} rows)")
    print(f"  {RAW_DIR}\\sales_data.csv            ({len(sales_data)} rows)")
    print(f"  {RAW_DIR}\\sales_data_faulty.csv     ({len(sales_data_faulty)} rows)")
    print(f"  {TESTS_DIR}\\golden_dataset.csv       ({len(golden)} rows)")
    print(f"  {TESTS_DIR}\\fault_dataset.csv        ({len(fault)} rows, {(fault['expected_fault_rule'] != '').sum()} faulty)")
    print(f"  {TESTS_DIR}\\fault_missing_column.csv")
    print(f"  {TESTS_DIR}\\fault_low_row_count.csv")
    print(f"  {TESTS_DIR}\\fault_transform_mismatch.csv")
    print(f"  {TESTS_DIR}\\fault_gold_schema_mismatch.csv")
    print(f"  {TESTS_DIR}\\fault_gold_incomplete.csv")


if __name__ == "__main__":
    main()
