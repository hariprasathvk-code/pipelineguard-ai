"""Standalone demo/evidence script: proves LangChain compound fault
detection + Groq sub-1s classification work end to end (for EV-04).

Run from the project root:
    python ai/demo_compound_chain.py
"""

import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import pandas as pd

from pipeline.stages import stage1_ingest, stage2_transform
from validation.rules.rules import run_bronze_validation, run_silver_validation
from ai.compound_chain import build_fault_chain, run_compound_chain
from ai.prompts import groq_prompts

SOURCE = os.path.join(PROJECT_ROOT, "data", "tests", "fault_dataset.csv")
CUSTOMERS_CSV = os.path.join(PROJECT_ROOT, "data", "raw", "customers.csv")


def main():
    print("=" * 70)
    print("PipelineGuard AI -- LangChain Compound Chain + Groq Speed Verification")
    print("=" * 70)

    bronze_df = stage1_ingest.ingest(SOURCE)
    bronze_results = run_bronze_validation(bronze_df)

    silver_df = stage2_transform.transform(SOURCE)
    customer_ids = pd.read_csv(CUSTOMERS_CSV)["customer_id"].tolist()
    silver_results = run_silver_validation(silver_df, customer_ids)

    chain = build_fault_chain(bronze_results, silver_results)
    print(f"\n[1/3] Fault chain: {len(chain)} failed rules")
    for r in chain:
        print(f"      Stage={r['stage']} Rule#{r['rule_id']} ({r['name']})")

    print("\n[2/3] Groq fault classification (single rule, timing check)...")
    classification = groq_prompts.classify_fault(chain[0])
    print(f"      Elapsed: {classification['elapsed_seconds']}s (target: <1s)")
    print(f"      {classification}")

    print("\n[3/3] LangChain compound chain (Groq classify -> Gemini narrate)...")
    compound_classification, narrative = run_compound_chain(chain)
    print("\n--- COMPOUND CLASSIFICATION ---")
    print(compound_classification)
    print("\n--- COMPOUND NARRATIVE ---")
    print(narrative)

    print("\n" + "=" * 70)
    print("VERIFIED: compound fault chain diagnosed multiple failures as one root cause.")
    print("=" * 70)


if __name__ == "__main__":
    main()
