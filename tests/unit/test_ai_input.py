"""Unit tests for ai.prompts.ai_input.ai_safe_rule_result.

Covers the two previously-uncovered branches -- the AI_DETAILS_MAX_CHARS
env override and the non-string (dict) details path -- plus the core
contract that the original rule_result is never mutated.
"""

import pytest

from ai.prompts.ai_input import (
    DEFAULT_DETAILS_MAX_CHARS,
    TRUNCATION_MARKER,
    ai_safe_rule_result,
)


def _rr(details):
    return {
        "rule_id": 12,
        "name": "freshness_check",
        "stage": "gold",
        "fault_category": "lineage_break",
        "success": False,
        "details": details,
    }


class TestEnvOverride:
    def test_custom_AI_DETAILS_MAX_CHARS_is_respected(self, monkeypatch):
        monkeypatch.setenv("AI_DETAILS_MAX_CHARS", "50")
        long_details = "x" * 400
        out = ai_safe_rule_result(_rr(long_details))

        assert TRUNCATION_MARKER in out["details"]
        # 60% head + marker + 40% tail of a 50-char budget
        assert out["details"] == "x" * 30 + TRUNCATION_MARKER + "x" * 20
        assert len(out["details"]) < len(long_details)

    def test_custom_limit_leaves_shorter_details_untouched(self, monkeypatch):
        monkeypatch.setenv("AI_DETAILS_MAX_CHARS", "500")
        details = "y" * 400
        out = ai_safe_rule_result(_rr(details))
        assert out["details"] == details
        assert TRUNCATION_MARKER not in out["details"]

    def test_unset_env_falls_back_to_2000_default(self, monkeypatch):
        monkeypatch.delenv("AI_DETAILS_MAX_CHARS", raising=False)
        assert DEFAULT_DETAILS_MAX_CHARS == 2000

        just_under = "z" * 2000
        assert ai_safe_rule_result(_rr(just_under))["details"] == just_under

        over = "z" * 2001
        out = ai_safe_rule_result(_rr(over))
        assert TRUNCATION_MARKER in out["details"]
        assert out["details"] == "z" * 1200 + TRUNCATION_MARKER + "z" * 800

    @pytest.mark.parametrize("bad_value", ["", "   ", "abc", "0", "-5", "3.5"])
    def test_invalid_or_nonpositive_env_falls_back_to_default(self, monkeypatch, bad_value):
        monkeypatch.setenv("AI_DETAILS_MAX_CHARS", bad_value)
        under = "q" * 2000
        over = "q" * 2500

        assert ai_safe_rule_result(_rr(under))["details"] == under  # 2000 default honored
        out = ai_safe_rule_result(_rr(over))
        assert TRUNCATION_MARKER in out["details"]

    def test_explicit_max_chars_arg_beats_env(self, monkeypatch):
        monkeypatch.setenv("AI_DETAILS_MAX_CHARS", "5000")
        out = ai_safe_rule_result(_rr("w" * 400), max_chars=50)
        assert TRUNCATION_MARKER in out["details"]


class TestNonStringDetails:
    def test_short_dict_details_pass_through_unchanged(self, monkeypatch):
        monkeypatch.delenv("AI_DETAILS_MAX_CHARS", raising=False)
        details = {"order_date": {"bad_rows": [1], "days_ago": 143, "direction": "stale"}}
        rr = _rr(details)
        out = ai_safe_rule_result(rr)

        assert out["details"] == details
        assert out["details"] is rr["details"]  # not copied, not stringified
        assert isinstance(out["details"], dict)

    def test_long_dict_details_are_stringified_and_truncated(self, monkeypatch):
        monkeypatch.setenv("AI_DETAILS_MAX_CHARS", "200")
        details = {"bad_rows": list(range(5000))}  # str() far exceeds 200 chars
        rendered_len = len(str(details))
        out = ai_safe_rule_result(_rr(details))

        assert isinstance(out["details"], str)
        assert TRUNCATION_MARKER in out["details"]
        assert len(out["details"]) < rendered_len
        assert out["details"].startswith("{'bad_rows': [0, 1, 2")

    def test_none_details_pass_through(self, monkeypatch):
        monkeypatch.delenv("AI_DETAILS_MAX_CHARS", raising=False)
        out = ai_safe_rule_result(_rr(None))
        assert out["details"] is None


class TestNoMutation:
    def test_original_dict_is_never_mutated_when_truncating(self, monkeypatch):
        monkeypatch.setenv("AI_DETAILS_MAX_CHARS", "100")
        original_details = "m" * 10_000
        rr = _rr(original_details)

        out = ai_safe_rule_result(rr)

        # returned copy is truncated...
        assert TRUNCATION_MARKER in out["details"]
        assert out is not rr
        # ...but the input is byte-for-byte intact
        assert rr["details"] == original_details
        assert len(rr["details"]) == 10_000
        assert rr == _rr(original_details)

    def test_original_dict_details_object_not_replaced(self, monkeypatch):
        monkeypatch.setenv("AI_DETAILS_MAX_CHARS", "50")
        details_obj = {"payload": "p" * 5000}
        rr = _rr(details_obj)

        ai_safe_rule_result(rr)

        assert rr["details"] is details_obj
        assert rr["details"] == {"payload": "p" * 5000}
