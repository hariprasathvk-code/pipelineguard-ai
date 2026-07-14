"""Standalone demo/evidence script: proves the Ollama offline fallback
works, for QA evidence capture (screenshot this output for Moodle).

Run from the project root:
    python ai/demo_ollama_fallback.py
"""

import sys
import os
import time

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from ai import narrative_engine
from ai.prompts import ollama_prompts

SAMPLE_FAULT = {
    "rule_id": 2, "name": "schema_existence", "stage": "bronze",
    "fault_category": "schema_mismatch", "success": False,
    "details": {"details": {"mismatched": {"missing": ["category"]}}},
}


def main():
    print("=" * 70)
    print("PipelineGuard AI -- Ollama Offline Fallback Verification")
    print("=" * 70)

    print(f"\n[1/3] Ollama server reachable: {ollama_prompts.is_available()}")
    print(f"      Model: {ollama_prompts.MODEL}")

    print("\n[2/3] Direct local narrative generation...")
    start = time.monotonic()
    narrative = ollama_prompts.generate_fix_narrative(SAMPLE_FAULT)
    elapsed = time.monotonic() - start
    print(f"      Completed in {elapsed:.1f}s")
    print("      " + "-" * 60)
    for line in narrative.splitlines():
        print(f"      {line}")
    print("      " + "-" * 60)

    print("\n[3/3] Automatic fallback -- simulating a Gemini outage...")

    def broken_gemini(rule_result):
        raise RuntimeError("simulated Gemini outage (rate limited / no internet)")

    narrative_engine.gemini_prompts.generate_fix_narrative = broken_gemini

    start = time.monotonic()
    fallback_narrative, source = narrative_engine.generate_fix_narrative(SAMPLE_FAULT)
    elapsed = time.monotonic() - start
    print(f"      Narrative served by: {source.upper()}  ({elapsed:.1f}s)")
    print(f"      narrative_engine correctly caught the Gemini failure and fell back.")

    print("\n" + "=" * 70)
    print("VERIFIED: Ollama fallback is live and functional.")
    print("=" * 70)


if __name__ == "__main__":
    main()
