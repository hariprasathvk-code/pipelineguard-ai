"""Generate AI fault classification + fix narratives for every failed
validation rule in dashboard/exports/validation_summary.csv.

For each unique (run_label, rule_id) row with status=FAIL:

  1. ai.prompts.groq_prompts.classify_fault()      -- fast severity / compound guess
  2. ai.narrative_engine.generate_fix_narrative()  -- Gemini-first, Ollama fallback
     (NOT gemini_prompts.generate_and_score(), which would skip the fallback)
  3. ai.prompts.gemini_prompts.score_narrative()   -- ONLY when the narrative
     actually came from Gemini. When it came from the Ollama fallback the
     score/gaps cells are intentionally left blank -- that is expected, not a bug.

Every failed rule produces EXACTLY ONE output row, even if Groq, Gemini and
Ollama all fail for it. Each of the three steps is guarded independently: a
failure is logged loudly (naming run_label / rule_id) and its columns are left
blank, but the row is still written. Rows are never silently dropped.

The oversized `details` payloads in validation_summary.csv (rule_id=12 /
kaggle_real_data is ~199k chars) are truncated for the model via
ai.prompts.ai_input.ai_safe_rule_result inside each prompt module -- the CSV
on disk stays complete and untruncated.

Usage:
    python ai/export_narratives_for_dashboard.py
"""

import logging
import os
import re
import sys
import time

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import pandas as pd

from ai.narrative_engine import generate_fix_narrative
from ai.prompts import gemini_prompts, groq_prompts

# Free-tier Gemini has a low requests-per-minute cap; a 429 with a short
# retryDelay clears on its own. Retry that many times before giving up and
# letting the Ollama fallback (inside narrative_engine) take the row.
GEMINI_RATE_LIMIT_RETRIES = int(os.getenv("GEMINI_RATE_LIMIT_RETRIES", "5"))
GEMINI_RETRY_MAX_WAIT = float(os.getenv("GEMINI_RETRY_MAX_WAIT", "75"))

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

SUMMARY_CSV = os.path.join(PROJECT_ROOT, "dashboard", "exports", "validation_summary.csv")
OUTPUT_CSV = os.path.join(PROJECT_ROOT, "dashboard", "exports", "ai_narratives.csv")

OUTPUT_COLUMNS = [
    "run_label", "rule_id", "rule_name", "stage", "fault_category",
    "severity", "likely_compound", "one_line_summary",
    "narrative", "narrative_source",
    "self_eval_score", "self_eval_gaps",
    "errors",
]


def _load_failed_rules():
    """One row per unique (run_label, rule_id) with status=FAIL, first kept."""
    df = pd.read_csv(SUMMARY_CSV)
    fails = df[df["status"] == "FAIL"].copy()
    fails = fails.drop_duplicates(subset=["run_label", "rule_id"], keep="first")
    return fails


def _rule_result_from_row(row):
    """Rebuild the failed rule-result dict shape the prompt modules expect."""
    return {
        "rule_id": int(row["rule_id"]),
        "name": row["rule_name"],
        "stage": row["stage"],
        "fault_category": row["fault_category"],
        "success": False,
        "details": row["details"],
    }


def _looks_rate_limited(exc):
    text = str(exc)
    return "429" in text or "RESOURCE_EXHAUSTED" in text or "rate limit" in text.lower()


def _retry_wait_seconds(exc, attempt):
    m = re.search(r"retry in ([\d.]+)s", str(exc))
    wait = float(m.group(1)) + 2 if m else min(2 ** attempt, 30)
    return min(wait, GEMINI_RETRY_MAX_WAIT)


def _call_gemini_with_retry(fn, *args, label=""):
    """Call a gemini_prompts function, retrying only on rate-limit 429s."""
    last = None
    for attempt in range(GEMINI_RATE_LIMIT_RETRIES + 1):
        try:
            return fn(*args)
        except Exception as exc:
            last = exc
            if not _looks_rate_limited(exc) or attempt == GEMINI_RATE_LIMIT_RETRIES:
                raise
            wait = _retry_wait_seconds(exc, attempt)
            logger.warning(
                "%s rate-limited (attempt %d/%d), sleeping %.1fs",
                label, attempt + 1, GEMINI_RATE_LIMIT_RETRIES, wait,
            )
            time.sleep(wait)
    raise last


def _generate_narrative(rule_result):
    """(narrative, source). Gives Gemini a retry budget for transient 429s,
    then falls back to narrative_engine (Gemini once more, then Ollama) so
    the offline fallback path is never skipped."""
    try:
        narrative = _call_gemini_with_retry(
            gemini_prompts.generate_fix_narrative, rule_result, label="gemini narrative",
        )
        return narrative, "gemini"
    except Exception as exc:
        logger.warning("Gemini narrative failed after retries (%s); using narrative_engine fallback", exc)
        return generate_fix_narrative(rule_result)


def _narrate_one(run_label, rule_id, rule_result):
    """Run the 3 AI steps for one failed rule, each guarded independently.

    Returns a dict of the AI-derived columns. Any step that fails leaves its
    columns blank and appends a message to ``errors`` -- the row is still
    produced by the caller regardless.
    """
    out = {
        "severity": "", "likely_compound": "", "one_line_summary": "",
        "narrative": "", "narrative_source": "",
        "self_eval_score": "", "self_eval_gaps": "",
        "errors": [],
    }

    # 1. Groq fast classification
    try:
        classification = groq_prompts.classify_fault(rule_result)
        out["severity"] = classification.get("severity") or ""
        lc = classification.get("likely_compound")
        out["likely_compound"] = "" if lc is None else lc
        out["one_line_summary"] = classification.get("one_line_summary") or ""
    except Exception as exc:
        msg = f"classify_fault: {type(exc).__name__}: {exc}"
        out["errors"].append(msg)
        logger.error("[%s rule_id=%s] %s", run_label, rule_id, msg)

    # 2. Fix narrative -- Gemini first, Ollama fallback (via narrative_engine)
    source = None
    try:
        narrative, source = _generate_narrative(rule_result)
        out["narrative"] = narrative
        out["narrative_source"] = source
    except Exception as exc:
        msg = f"generate_fix_narrative: {type(exc).__name__}: {exc}"
        out["errors"].append(msg)
        logger.error("[%s rule_id=%s] %s", run_label, rule_id, msg)

    # 3. Self-eval score -- ONLY for Gemini narratives. Ollama -> left blank.
    if source == "gemini":
        try:
            score, gaps = _call_gemini_with_retry(
                gemini_prompts.score_narrative, out["narrative"], label="gemini score",
            )
            if score is None:
                raise ValueError(f"no parseable SCORE line (raw: {gaps!r})")
            out["self_eval_score"] = score
            out["self_eval_gaps"] = gaps
        except Exception as exc:
            msg = f"score_narrative: {type(exc).__name__}: {exc}"
            out["errors"].append(msg)
            logger.error("[%s rule_id=%s] %s", run_label, rule_id, msg)
    elif source == "ollama":
        logger.info(
            "[%s rule_id=%s] narrative from Ollama fallback -- score/gaps left blank (expected)",
            run_label, rule_id,
        )

    return out


def main():
    fails = _load_failed_rules()
    logger.info("Found %d unique failed (run_label, rule_id) rows to narrate", len(fails))

    output_rows = []
    rows_with_errors = []

    for _, row in fails.iterrows():
        run_label = row["run_label"]
        rule_id = int(row["rule_id"])
        rule_result = _rule_result_from_row(row)

        ai_cols = _narrate_one(run_label, rule_id, rule_result)
        errors = ai_cols.pop("errors")

        output_rows.append({
            "run_label": run_label,
            "rule_id": rule_id,
            "rule_name": row["rule_name"],
            "stage": row["stage"],
            "fault_category": row["fault_category"],
            **ai_cols,
            "errors": " | ".join(errors),
        })

        if errors:
            rows_with_errors.append((run_label, rule_id))
        logger.info(
            "row done: run_label=%r rule_id=%s source=%s score=%s errors=%d",
            run_label, rule_id, ai_cols["narrative_source"] or "-",
            ai_cols["self_eval_score"] if ai_cols["self_eval_score"] != "" else "-",
            len(errors),
        )

    out_df = pd.DataFrame(output_rows, columns=OUTPUT_COLUMNS)
    os.makedirs(os.path.dirname(OUTPUT_CSV), exist_ok=True)
    out_df.to_csv(OUTPUT_CSV, index=False)

    logger.info("Wrote %d/%d rows to %s", len(output_rows), len(fails), OUTPUT_CSV)
    assert len(output_rows) == len(fails), "row count mismatch -- a failed rule was dropped"

    gemini_scored = sum(
        1 for r in output_rows
        if r["narrative_source"] == "gemini" and isinstance(r["self_eval_score"], int)
    )
    logger.info("%d row(s) have a Gemini narrative with a numeric self_eval_score", gemini_scored)
    if rows_with_errors:
        logger.warning(
            "%d row(s) had at least one step fail (still written, blanks + errors column): %s",
            len(rows_with_errors), rows_with_errors,
        )


if __name__ == "__main__":
    main()
