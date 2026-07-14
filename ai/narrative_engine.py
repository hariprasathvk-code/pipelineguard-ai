"""Unified fix-narrative entry point with automatic offline fallback.

Tries Gemini first (Layer 3's primary, higher-quality narrative engine).
If Gemini is unreachable -- rate limited, no internet, API error -- falls
back to the local Ollama model so a live demo never degrades (Risk #1
mitigation in the proposal).
"""

import logging

from ai.prompts import gemini_prompts, ollama_prompts

logger = logging.getLogger(__name__)


def generate_fix_narrative(rule_result):
    """Returns (narrative: str, source: 'gemini' | 'ollama')."""
    try:
        return gemini_prompts.generate_fix_narrative(rule_result), "gemini"
    except Exception as exc:
        logger.warning("Gemini narrative generation failed (%s), falling back to Ollama", exc)
        return ollama_prompts.generate_fix_narrative(rule_result), "ollama"
