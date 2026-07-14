"""Unit tests for the LangChain compound-fault chain.

build_fault_chain is pure and tested directly. run_compound_chain's LLM
calls are swapped for fake RunnableLambda stand-ins via its groq_llm /
gemini_llm injection params -- no live API calls here; live verification
belongs in tests/e2e.
"""

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from ai.compound_chain import build_fault_chain, run_compound_chain

PASS = {"rule_id": 1, "name": "null_check", "stage": "bronze",
        "fault_category": "data_type_error", "success": True, "details": {}}
BRONZE_FAIL = {"rule_id": 3, "name": "type_validation", "stage": "bronze",
               "fault_category": "data_type_error", "success": False,
               "details": {"unit_price": {"bad_rows": [1]}}}
SILVER_FAIL = {"rule_id": 8, "name": "transformation_correctness", "stage": "silver",
               "fault_category": "schema_mismatch", "success": False,
               "details": {"total_amount": {"bad_rows": [1]}}}
GOLD_FAIL = {"rule_id": 11, "name": "completeness_check", "stage": "gold",
             "fault_category": "lineage_break", "success": False,
             "details": {"total_amount": {"bad_rows": [1]}}}


class TestBuildFaultChain:
    def test_flattens_only_failures_in_stage_order(self):
        bronze_results = [PASS, BRONZE_FAIL]
        silver_results = [SILVER_FAIL]
        gold_results = [GOLD_FAIL]

        chain = build_fault_chain(bronze_results, silver_results, gold_results)

        assert chain == [BRONZE_FAIL, SILVER_FAIL, GOLD_FAIL]

    def test_empty_when_everything_passes(self):
        assert build_fault_chain([PASS], [PASS]) == []


class TestRunCompoundChain:
    def test_raises_on_empty_chain(self):
        with pytest.raises(ValueError):
            run_compound_chain([])

    def test_pipes_classification_into_narrative_prompt(self):
        fake_groq = RunnableLambda(lambda _: AIMessage(content='{"origin_stage": "bronze"}'))
        seen_narrative_inputs = {}

        def fake_gemini_fn(prompt_value):
            seen_narrative_inputs["text"] = prompt_value.to_string()
            return AIMessage(content="1. Root cause...\n2. Affected stages...")

        fake_gemini = RunnableLambda(fake_gemini_fn)

        classification, narrative = run_compound_chain(
            [BRONZE_FAIL, SILVER_FAIL], groq_llm=fake_groq, gemini_llm=fake_gemini
        )

        assert classification == '{"origin_stage": "bronze"}'
        assert narrative.startswith("1. Root cause")
        assert '{"origin_stage": "bronze"}' in seen_narrative_inputs["text"]
        assert "Rule#3" in seen_narrative_inputs["text"]
        assert "Rule#8" in seen_narrative_inputs["text"]
