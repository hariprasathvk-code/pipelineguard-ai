"""Gemini fix-narrative generation + AI self-evaluation (Layer 3).

Given a failed validation rule result (see validation/rules/rules.py),
generates a plain-English fix narrative -- root cause, affected stage,
exact code fix, prevention strategy -- then scores its own narrative for
technical accuracy and actionability (the proposal's AI self-evaluation
QA activity: every narrative must score >= 4/5).
"""

import json
import os
import re
from datetime import date

from dotenv import load_dotenv
from google import genai
from google.genai import types

from ai.prompts.ai_input import ai_safe_rule_result

load_dotenv()

# Deterministic decoding, same as groq_prompts.py -- keeps narrative text
# and self-eval scores stable across runs (the QA activity needs a
# reproducible >= 4/5, not a score that drifts run to run).
_GEN_CONFIG = types.GenerateContentConfig(temperature=0)

# The proposal pins "gemini-2.5-flash", but that exact model id is blocked
# for newly created API keys ("no longer available to new users").
# "gemini-flash-latest" aliases Google's current default Flash model, but
# free-tier quota is per-project-PER-MODEL (20 req/day) and that alias's
# target is easily exhausted -- set GEMINI_MODEL to a model that still has
# budget (e.g. gemini-flash-lite-latest). compound_chain.py reads the same var.
DEFAULT_GEMINI_MODEL = "gemini-flash-latest"
MODEL = os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NARRATIVE_LOG_PATH = os.path.join(PROJECT_ROOT, "ai", "narratives", "narrative_log.jsonl")

_client = None


def _get_client():
    global _client
    if _client is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY not set in .env")
        _client = genai.Client(api_key=api_key)
    return _client


NARRATIVE_PROMPT_TEMPLATE = """You are a senior data engineer reviewing a failed data pipeline validation rule.

Rule failed: #{rule_id} - {rule_name}
Pipeline stage: {stage}
Fault category: {fault_category}
Failure details: {details}

Write a plain-English fix narrative with exactly these four sections:
1. Root cause - what specifically went wrong, in one or two sentences.
2. Affected stages - which pipeline stage(s) downstream of {stage} are impacted.
3. Exact fix - a concrete, specific code-level fix (e.g. a CAST, a rename, a null-handling change).
4. Prevention strategy - how to stop this fault from recurring.

Keep each section to 1-3 sentences. Be specific to the actual failure details given, not generic advice."""

SELF_EVAL_PROMPT_TEMPLATE = """Rate the following data pipeline fix narrative on a scale of 1-5 for:
- Technical accuracy (is the fix correct and specific to the failure?)
- Actionability (could an engineer apply this fix directly?)

Narrative:
---
{narrative}
---

Respond in exactly this format:
SCORE: <integer 1-5>
GAPS: <one sentence on what's missing or could be improved, or "none">"""


def generate_fix_narrative(rule_result):
    """rule_result: one dict from rules.py (rule_id, name, stage, fault_category, success, details)."""
    if rule_result["success"]:
        raise ValueError("generate_fix_narrative expects a failed rule result")

    rule_result = ai_safe_rule_result(rule_result)
    prompt = NARRATIVE_PROMPT_TEMPLATE.format(
        rule_id=rule_result["rule_id"],
        rule_name=rule_result["name"],
        stage=rule_result["stage"],
        fault_category=rule_result["fault_category"],
        details=rule_result["details"],
    )
    response = _get_client().models.generate_content(
        model=MODEL, contents=prompt, config=_GEN_CONFIG
    )
    return response.text.strip()


def score_narrative(narrative):
    """Returns (score: int | None, gaps: str)."""
    prompt = SELF_EVAL_PROMPT_TEMPLATE.format(narrative=narrative)
    response = _get_client().models.generate_content(
        model=MODEL, contents=prompt, config=_GEN_CONFIG
    )
    text = response.text.strip()

    score_match = re.search(r"SCORE:\s*(\d)", text)
    gaps_match = re.search(r"GAPS:\s*(.+)", text, re.DOTALL)

    score = int(score_match.group(1)) if score_match else None
    gaps = gaps_match.group(1).strip() if gaps_match else text
    return score, gaps


def generate_and_score(rule_result):
    """Generates a narrative and immediately self-evaluates it. Returns a
    dict ready to log as QA evidence."""
    narrative = generate_fix_narrative(rule_result)
    score, gaps = score_narrative(narrative)
    return {
        "rule_id": rule_result["rule_id"],
        "rule_name": rule_result["name"],
        "stage": rule_result["stage"],
        "narrative": narrative,
        "self_eval_score": score,
        "self_eval_gaps": gaps,
    }


def log_narrative(entry, log_path=NARRATIVE_LOG_PATH):
    """Appends one narrative+score entry to the JSONL evidence log."""
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "a") as f:
        f.write(json.dumps(entry, default=str) + "\n")
