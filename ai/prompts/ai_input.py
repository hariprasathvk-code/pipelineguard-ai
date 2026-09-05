"""Context-length safety for AI prompt inputs.

Some validation rules record enormous ``details`` payloads -- e.g. the
kaggle_real_data freshness_check row in
dashboard/exports/validation_summary.csv carries a ~199k-character
``details`` field listing every bad row index. Fed verbatim into a Groq
or Gemini prompt this blows the model's context window
(``context_length_exceeded``).

``ai_safe_rule_result`` returns a *copy* of a rule-result dict with an
oversized ``details`` field truncated to a head + marker + tail slice
that keeps both ends of the payload (the start usually names the columns
/ failure shape, the end often carries summary counts). The original
dict is never mutated -- validation_summary.csv must stay complete and
untruncated on disk.

The threshold is configurable via the ``AI_DETAILS_MAX_CHARS`` env var
(default 2000).
"""

import os

DEFAULT_DETAILS_MAX_CHARS = 2000
TRUNCATION_MARKER = "[TRUNCATED FOR AI CONTEXT]"


def _details_max_chars():
    raw = os.getenv("AI_DETAILS_MAX_CHARS")
    if raw is None or str(raw).strip() == "":
        return DEFAULT_DETAILS_MAX_CHARS
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_DETAILS_MAX_CHARS
    return value if value > 0 else DEFAULT_DETAILS_MAX_CHARS


def _truncate(text, max_chars):
    """first-60% + marker + last-40% of ``text`` (a string)."""
    if len(text) <= max_chars:
        return text
    head_len = int(max_chars * 0.6)
    tail_len = int(max_chars * 0.4)
    head = text[:head_len]
    tail = text[len(text) - tail_len:] if tail_len else ""
    return f"{head}{TRUNCATION_MARKER}{tail}"


def ai_safe_rule_result(rule_result, max_chars=None):
    """Return a shallow copy of ``rule_result`` safe to interpolate into an
    LLM prompt: any ``details`` value whose string form exceeds
    ``max_chars`` (default: ``AI_DETAILS_MAX_CHARS`` env or 2000) is
    replaced with a truncated string. The input dict is never mutated.

    ``details`` may be a str (as read back from validation_summary.csv) or
    any other object (a dict, straight from rules.py); non-string details
    are only stringified/truncated when they are actually too long,
    otherwise the original object is passed through untouched.
    """
    if max_chars is None:
        max_chars = _details_max_chars()

    safe = dict(rule_result)
    details = safe.get("details")

    if isinstance(details, str):
        safe["details"] = _truncate(details, max_chars)
    elif details is not None:
        rendered = str(details)
        if len(rendered) > max_chars:
            safe["details"] = _truncate(rendered, max_chars)

    return safe
