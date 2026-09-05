"""Unit tests for the Gemini narrative/self-eval parsing logic.

These mock the Gemini client entirely -- no live API calls, no quota
usage, no network dependency. Live-API verification (does Gemini
actually produce a good narrative?) belongs in tests/e2e, not here.
"""

import pytest

from ai.prompts import gemini_prompts


class FakeResponse:
    def __init__(self, text):
        self.text = text


class FakeModels:
    def __init__(self, text):
        self._text = text

    def generate_content(self, model, contents, config=None):
        return FakeResponse(self._text)


class FakeClient:
    def __init__(self, text):
        self.models = FakeModels(text)


def _patch_client(monkeypatch, text):
    fake_client = FakeClient(text)
    monkeypatch.setattr(gemini_prompts, "_get_client", lambda: fake_client)
    return fake_client


class TestGenerateFixNarrative:
    def test_rejects_a_passing_rule_result(self):
        passing_result = {"rule_id": 1, "name": "null_check", "stage": "bronze",
                           "fault_category": "data_type_error", "success": True, "details": {}}
        with pytest.raises(ValueError):
            gemini_prompts.generate_fix_narrative(passing_result)

    def test_returns_stripped_model_text(self, monkeypatch):
        _patch_client(monkeypatch, "  narrative text  \n")
        failing_result = {"rule_id": 2, "name": "schema_existence", "stage": "bronze",
                           "fault_category": "schema_mismatch", "success": False, "details": {}}
        narrative = gemini_prompts.generate_fix_narrative(failing_result)
        assert narrative == "narrative text"


class TestScoreNarrative:
    def test_parses_score_and_gaps(self, monkeypatch):
        _patch_client(monkeypatch, "SCORE: 4\nGAPS: missing a rollback step")
        score, gaps = gemini_prompts.score_narrative("some narrative")
        assert score == 4
        assert gaps == "missing a rollback step"

    def test_parses_none_gaps(self, monkeypatch):
        _patch_client(monkeypatch, "SCORE: 5\nGAPS: none")
        score, gaps = gemini_prompts.score_narrative("some narrative")
        assert score == 5
        assert gaps == "none"

    def test_handles_missing_score_gracefully(self, monkeypatch):
        _patch_client(monkeypatch, "this response doesn't follow the format")
        score, gaps = gemini_prompts.score_narrative("some narrative")
        assert score is None
        assert gaps == "this response doesn't follow the format"


class TestGenerateAndScore:
    def test_combines_narrative_and_score(self, monkeypatch):
        responses = iter(["a fix narrative", "SCORE: 4\nGAPS: none"])
        fake_client = FakeClient("")
        fake_client.models.generate_content = lambda model, contents, config=None: FakeResponse(next(responses))
        monkeypatch.setattr(gemini_prompts, "_get_client", lambda: fake_client)

        failing_result = {"rule_id": 7, "name": "referential_integrity", "stage": "silver",
                           "fault_category": "schema_mismatch", "success": False, "details": {}}
        entry = gemini_prompts.generate_and_score(failing_result)

        assert entry["rule_id"] == 7
        assert entry["narrative"] == "a fix narrative"
        assert entry["self_eval_score"] == 4
