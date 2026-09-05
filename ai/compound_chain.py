"""LangChain compound-fault chain (Week 7).

The proposal's key architectural differentiator: when multiple rules fail
across Bronze/Silver/Gold in the same pipeline run, this chains their
failure context together so a type error in Silver that's actually
downstream of a schema drift in Bronze gets diagnosed as ONE root cause,
not two separate faults.

Composed as a single LangChain Runnable sequence: format the failure
chain -> Groq classifies + estimates origin (fast) -> Gemini writes one
consolidated fix narrative (deep).
"""

import os

from dotenv import load_dotenv
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq

from ai.prompts.ai_input import ai_safe_rule_result

load_dotenv()

# Kept in sync with ai/prompts/groq_prompts.py -- both read GROQ_MODEL.
# llama-3.3-70b-versatile (the proposal's pick) is now 404 for this
# account; qwen/qwen3.8-27b is confirmed live via the Groq models API.
DEFAULT_GROQ_MODEL = "qwen/qwen3.8-27b"
GROQ_MODEL = os.getenv("GROQ_MODEL") or DEFAULT_GROQ_MODEL
# 'gemini-2.5-flash' pinned in the proposal is blocked for new API keys;
# 'gemini-flash-latest' resolves to Google's current default Flash model.
# Overridable via GEMINI_MODEL (same var gemini_prompts.py reads) so an
# exhausted per-model free-tier quota can be dodged.
DEFAULT_GEMINI_MODEL = "gemini-flash-latest"
GEMINI_MODEL = os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL

_classify_prompt = ChatPromptTemplate.from_template(
    "You are a fast fault classifier for a data pipeline. Given a chain of "
    "validation rule failures across pipeline stages (Bronze -> Silver -> Gold) "
    "from the SAME pipeline run, determine whether they share a single root "
    "cause and where it originated.\n\n"
    "Failure chain (in stage order):\n{chain_summary}\n\n"
    "Respond in exactly this JSON format, nothing else:\n"
    '{{"origin_stage": "<bronze|silver|gold>", "root_cause_rule_id": <int>, '
    '"is_compound": <true|false>, "one_line_summary": "<one sentence>"}}'
)

_narrative_prompt = ChatPromptTemplate.from_template(
    "You are a senior data engineer writing a fix narrative for a data "
    "pipeline fault.\n\n"
    "Groq's fast classification of this failure chain:\n{classification}\n\n"
    "Full failure chain (in stage order):\n{chain_summary}\n\n"
    "Write a plain-English fix narrative with exactly these four sections:\n"
    "1. Root cause - if is_compound is true, explain it as ONE root cause "
    "that produced multiple downstream rule failures, not separate faults.\n"
    "2. Affected stages\n"
    "3. Exact fix - concrete, code-level, applied at the origin stage.\n"
    "4. Prevention strategy\n"
    "Keep each section to 1-3 sentences, specific to the failures given."
)


def build_fault_chain(*rule_result_lists):
    """Flattens the failed rules from any number of stage reports (passed
    in stage order, e.g. bronze_results, silver_results, gold_results)
    into a single ordered failure chain for the same pipeline run."""
    chain = []
    for results in rule_result_lists:
        chain.extend(r for r in results if not r["success"])
    return chain


def _format_chain(rule_chain):
    lines = []
    for r in rule_chain:
        r = ai_safe_rule_result(r)
        lines.append(
            f"- Stage={r['stage']} Rule#{r['rule_id']} ({r['name']}, {r['fault_category']}): {r['details']}"
        )
    return "\n".join(lines)


def _get_groq_llm():
    return ChatGroq(model=GROQ_MODEL, api_key=os.getenv("GROQ_API_KEY"), temperature=0)


def _get_gemini_llm():
    return ChatGoogleGenerativeAI(model=GEMINI_MODEL, google_api_key=os.getenv("GEMINI_API_KEY"))


def run_compound_chain(rule_chain, groq_llm=None, gemini_llm=None):
    """Runs the LangChain compound-fault chain end to end.

    rule_chain: output of build_fault_chain() -- ordered list of failed
    rule-result dicts spanning one or more stages from the same run.

    Returns (classification: str, narrative: str).
    """
    if not rule_chain:
        raise ValueError("run_compound_chain requires at least one failed rule result")

    chain_summary = _format_chain(rule_chain)

    classify_chain = _classify_prompt | (groq_llm or _get_groq_llm()) | StrOutputParser()
    classification = classify_chain.invoke({"chain_summary": chain_summary})

    narrative_chain = _narrative_prompt | (gemini_llm or _get_gemini_llm()) | StrOutputParser()
    narrative = narrative_chain.invoke({
        "classification": classification,
        "chain_summary": chain_summary,
    })

    return classification, narrative
