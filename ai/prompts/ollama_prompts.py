"""Ollama local fallback (Layer 3) -- offline fix-narrative generation.

Runs entirely on localhost via the Ollama REST API: no API key, no rate
limits, no internet dependency. Used when Gemini is unreachable (rate
limit, no internet) so a live demo never degrades (Risk #1 mitigation
in the proposal).
"""

import os

import requests

from ai.prompts.ai_input import ai_safe_rule_result
from ai.prompts.gemini_prompts import NARRATIVE_PROMPT_TEMPLATE

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
# The proposal specifies llama3.1:8b, but on CPU-only hardware (no GPU on
# this machine) it took 232s-600s+ per call -- not viable as an "instant"
# live-demo failsafe. llama3.2:1b trades some narrative depth for speed
# and is what actually meets the "zero visible degradation" demo goal.
MODEL = "llama3.2:1b"


def is_available():
    """True if the local Ollama server is reachable."""
    try:
        response = requests.get(f"{OLLAMA_HOST}/api/version", timeout=2)
        return response.status_code == 200
    except requests.RequestException:
        return False


def generate_fix_narrative(rule_result):
    """Same interface as gemini_prompts.generate_fix_narrative, served
    entirely locally."""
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
    response = requests.post(
        f"{OLLAMA_HOST}/api/generate",
        json={"model": MODEL, "prompt": prompt, "stream": False},
        timeout=90,
    )
    response.raise_for_status()
    return response.json()["response"].strip()
