"""Groq fault classification (Layer 3, Week 7).

Groq's Llama 3.3 70B is used for the fast leg of the AI layer: classifying
a single failed rule and estimating whether it looks like part of a
larger compound fault, in well under a second. The slower, deeper
compound-chain diagnosis across stages lives in ai/compound_chain.py.
"""

import json
import os
import re
import time

from dotenv import load_dotenv
from groq import Groq

from ai.prompts.ai_input import ai_safe_rule_result

load_dotenv()

# llama-3.3-70b-versatile (the proposal's pick) is now 404 for this
# account. qwen/qwen3.8-27b is confirmed live via the Groq models API and
# returns clean single-line JSON in ~0.5s with no <think> preamble.
# Override with GROQ_MODEL; compound_chain.py reads the same var.
DEFAULT_GROQ_MODEL = "qwen/qwen3.8-27b"
MODEL = os.getenv("GROQ_MODEL") or DEFAULT_GROQ_MODEL

_client = None


def _get_client():
    global _client
    if _client is None:
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise RuntimeError("GROQ_API_KEY not set in .env")
        _client = Groq(api_key=api_key)
    return _client


CLASSIFY_PROMPT_TEMPLATE = """Classify this data pipeline validation failure. Be fast and terse.

Rule failed: #{rule_id} - {rule_name}
Pipeline stage: {stage}
Fault category: {fault_category}
Failure details: {details}

Respond in exactly this JSON format, nothing else:
{{"severity": "<low|medium|high>", "likely_compound": <true|false>, "one_line_summary": "<one sentence>"}}"""


def classify_fault(rule_result):
    """rule_result: one failed dict from rules.py.

    Returns a dict: severity, likely_compound, one_line_summary,
    elapsed_seconds.
    """
    if rule_result["success"]:
        raise ValueError("classify_fault expects a failed rule result")

    rule_result = ai_safe_rule_result(rule_result)
    prompt = CLASSIFY_PROMPT_TEMPLATE.format(
        rule_id=rule_result["rule_id"],
        rule_name=rule_result["name"],
        stage=rule_result["stage"],
        fault_category=rule_result["fault_category"],
        details=rule_result["details"],
    )

    start = time.monotonic()
    response = _get_client().chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
    )
    elapsed = time.monotonic() - start

    text = response.choices[0].message.content.strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    parsed = json.loads(match.group(0)) if match else {}

    return {
        "severity": parsed.get("severity"),
        "likely_compound": parsed.get("likely_compound"),
        "one_line_summary": parsed.get("one_line_summary"),
        "elapsed_seconds": round(elapsed, 3),
    }
