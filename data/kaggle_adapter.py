"""Adapts a raw Kaggle Superstore-style CSV into PipelineGuard AI's schema.

Works with any of the common Kaggle "Superstore Sales" dataset mirrors
(vivek468/superstore-dataset-final, akelvarghese/global-superstore-sales-dataset,
nayakganesh007/superstore-sales-dataset, etc.) -- they're all derived from
the same original Tableau Sample Superstore data and share the same core
columns, just with minor naming variations this adapter tolerates via
case/whitespace-insensitive column matching.

Produces two files matching our existing schema exactly, so the rest of
the pipeline (stage1/2/3, all 12 rules, tests, Airflow, Power BI) needs
no changes to consume them:
    data/raw/sales_data_kaggle.csv   (order_id, customer_id, customer_age,
                                       product, category, quantity,
                                       unit_price, order_date, region)
    data/raw/customers_kaggle.csv    (customer_id, customer_name, region,
                                       customer_since_date)

Fields not present in the source data are derived, not fabricated from
nothing:
  - customer_age: not in the source. Synthesized once per unique customer
    (deterministic, seed=42) -- same approach as our fully-synthetic
    dataset's customers.csv.
  - customer_since_date: derived as each customer's earliest order date,
    which is more realistic than a synthetic value.
  - unit_price: the source gives line-total "Sales", not a per-unit price.
    Derived as Sales / Quantity.

Usage:
    python data/kaggle_adapter.py <path_to_raw_kaggle_csv>
"""

import os
import sys

import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(PROJECT_ROOT, "data", "raw")
SEED = 42


def _normalize(name):
    return name.strip().lower().replace(" ", "").replace("_", "").replace("-", "")


def _find_column(df, *candidates):
    lookup = {_normalize(c): c for c in df.columns}
    for candidate in candidates:
        key = _normalize(candidate)
        if key in lookup:
            return lookup[key]
    raise KeyError(f"none of {candidates} found in columns {list(df.columns)}")


def adapt(raw_csv_path):
    """Reads a raw Kaggle Superstore-shaped CSV, returns (sales_df, customers_df)
    matching our schema."""
    raw = pd.read_csv(raw_csv_path, encoding="latin-1")

    order_id_col = _find_column(raw, "Order ID", "OrderID")
    customer_id_col = _find_column(raw, "Customer ID", "CustomerID")
    customer_name_col = _find_column(raw, "Customer Name", "CustomerName")
    product_col = _find_column(raw, "Product Name", "ProductName")
    category_col = _find_column(raw, "Category")
    quantity_col = _find_column(raw, "Quantity")
    sales_col = _find_column(raw, "Sales")
    order_date_col = _find_column(raw, "Order Date", "OrderDate")
    region_col = _find_column(raw, "Region")

    order_date = pd.to_datetime(raw[order_date_col], errors="coerce")

    unique_customers = sorted(raw[customer_id_col].dropna().unique())
    rng = np.random.default_rng(SEED)
    age_map = dict(zip(unique_customers, rng.integers(18, 81, size=len(unique_customers))))

    sales = pd.DataFrame({
        "order_id": raw[order_id_col],
        "customer_id": raw[customer_id_col],
        "customer_age": raw[customer_id_col].map(age_map),
        "product": raw[product_col],
        "category": raw[category_col],
        "quantity": raw[quantity_col],
        "unit_price": (raw[sales_col] / raw[quantity_col]).round(2),
        "order_date": order_date.dt.strftime("%Y-%m-%d"),
        "region": raw[region_col],
    })

    customers = (
        raw.assign(_order_date=order_date)
        .groupby(customer_id_col)
        .agg(
            customer_name=(customer_name_col, "first"),
            region=(region_col, lambda s: s.mode().iat[0]),
            customer_since_date=("_order_date", "min"),
        )
        .reset_index()
        .rename(columns={customer_id_col: "customer_id"})
    )
    customers["customer_since_date"] = customers["customer_since_date"].dt.strftime("%Y-%m-%d")

    return sales, customers


def main(raw_csv_path):
    sales, customers = adapt(raw_csv_path)

    os.makedirs(RAW_DIR, exist_ok=True)
    sales_path = os.path.join(RAW_DIR, "sales_data_kaggle.csv")
    customers_path = os.path.join(RAW_DIR, "customers_kaggle.csv")
    sales.to_csv(sales_path, index=False)
    customers.to_csv(customers_path, index=False)

    print(f"Adapted {len(sales)} rows, {len(customers)} unique customers")
    print(f"  {sales_path}")
    print(f"  {customers_path}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python data/kaggle_adapter.py <path_to_raw_kaggle_csv>")
        sys.exit(1)
    main(sys.argv[1])
