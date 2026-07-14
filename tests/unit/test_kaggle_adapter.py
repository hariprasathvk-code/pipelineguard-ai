"""Unit tests for the Kaggle Superstore adapter.

Uses a small hand-built CSV matching the real Kaggle Superstore schema
(Order ID, Customer ID, Customer Name, Category, Product Name, Sales,
Quantity, Order Date, Region) so the transform logic is proven correct
independent of actually having the real multi-thousand-row download.
"""

import os

import pandas as pd
import pytest

from data.kaggle_adapter import adapt

SAMPLE_CSV = """Row ID,Order ID,Order Date,Ship Date,Ship Mode,Customer ID,Customer Name,Segment,Country,City,State,Postal Code,Region,Product ID,Category,Sub-Category,Product Name,Sales,Quantity,Discount,Profit
1,CA-2024-100001,01/15/2024,01/18/2024,Standard Class,CG-12520,Claire Gute,Consumer,United States,Henderson,Kentucky,42420,South,FUR-BO-10001798,Furniture,Bookcases,Bush Somerset Bookcase,261.96,2,0.0,41.91
2,CA-2024-100001,01/15/2024,01/18/2024,Standard Class,CG-12520,Claire Gute,Consumer,United States,Henderson,Kentucky,42420,South,FUR-CH-10000454,Furniture,Chairs,Hon Deluxe Chair,731.94,3,0.0,219.58
3,CA-2024-100002,03/22/2024,03/26/2024,Standard Class,DV-13045,Darrin Van Huff,Corporate,United States,Los Angeles,California,90036,West,OFF-LA-10000240,Office Supplies,Labels,Avery Labels,14.62,2,0.0,6.87
4,US-2024-100003,07/09/2024,07/13/2024,Standard Class,CG-12520,Claire Gute,Consumer,United States,Fort Lauderdale,Florida,33311,South,TEC-PH-10002033,Technology,Phones,Apple iPhone,907.15,5,0.45,-383.03
"""


@pytest.fixture
def sample_csv_path(tmp_path):
    path = tmp_path / "sample_kaggle_superstore.csv"
    path.write_text(SAMPLE_CSV)
    return str(path)


class TestAdapt:
    def test_produces_expected_sales_columns(self, sample_csv_path):
        sales, _ = adapt(sample_csv_path)
        assert list(sales.columns) == [
            "order_id", "customer_id", "customer_age", "product", "category",
            "quantity", "unit_price", "order_date", "region",
        ]
        assert len(sales) == 4

    def test_unit_price_derived_from_sales_over_quantity(self, sample_csv_path):
        sales, _ = adapt(sample_csv_path)
        row = sales.iloc[0]
        assert row["unit_price"] == pytest.approx(261.96 / 2, abs=0.01)

    def test_order_date_reformatted_to_iso(self, sample_csv_path):
        sales, _ = adapt(sample_csv_path)
        assert sales.iloc[0]["order_date"] == "2024-01-15"
        assert sales.iloc[2]["order_date"] == "2024-03-22"

    def test_customer_age_synthesized_consistently_per_customer(self, sample_csv_path):
        sales, _ = adapt(sample_csv_path)
        cg_rows = sales[sales["customer_id"] == "CG-12520"]
        assert cg_rows["customer_age"].nunique() == 1
        assert 18 <= cg_rows["customer_age"].iloc[0] <= 80

    def test_customers_table_has_one_row_per_unique_customer(self, sample_csv_path):
        _, customers = adapt(sample_csv_path)
        assert len(customers) == 2  # CG-12520 and DV-13045
        assert set(customers["customer_id"]) == {"CG-12520", "DV-13045"}

    def test_customer_since_date_is_earliest_order(self, sample_csv_path):
        _, customers = adapt(sample_csv_path)
        cg = customers[customers["customer_id"] == "CG-12520"].iloc[0]
        assert cg["customer_since_date"] == "2024-01-15"  # earlier of Jan 15 and Jul 09

    def test_tolerates_column_name_variations(self, tmp_path):
        variant_csv = SAMPLE_CSV.replace("Order ID", "OrderID").replace("Customer ID", "customer_id")
        path = tmp_path / "variant.csv"
        path.write_text(variant_csv)
        sales, customers = adapt(str(path))
        assert len(sales) == 4
        assert len(customers) == 2
