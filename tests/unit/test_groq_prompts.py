"""Unit tests for the Groq fault-classification parsing logic.

Mocks the Groq client entirely -- no live API calls. Live-API verification
(does Groq actually classify correctly?) belongs in tests/e2e.
"""

import pytest

from ai.prompts import groq_prompts


class FakeMessage:
    def __init__(self, content):
        self.content = content


class FakeChoice:
    def __init__(self, content):
        self.message = FakeMessage(content)


class FakeCompletion:
    def __init__(self, content):
        self.choices = [FakeChoice(content)]


class FakeCompletions:
    def __init__(self, content):
        self._content = content

    def create(self, model, messages, temperature):
        return FakeCompletion(self._content)


class FakeChat:
    def __init__(self, content):
        self.completions = FakeCompletions(content)


class FakeClient:
    def __init__(self, content):
        self.chat = FakeChat(content)


FAILING_RULE = {
    "rule_id": 3, "name": "type_validation", "stage": "bronze",
    "fault_category": "data_type_error", "success": False,
    "details": {"unit_price": {"bad_rows": [1], "bad_values": ["expensive"]}},
}


class TestClassifyFault:
    def test_rejects_a_passing_rule_result(self):
        passing_result = {**FAILING_RULE, "success": True}
        with pytest.raises(ValueError):
            groq_prompts.classify_fault(passing_result)

    def test_parses_json_response(self, monkeypatch):
        content = '{"severity": "high", "likely_compound": true, "one_line_summary": "bad type"}'
        monkeypatch.setattr(groq_prompts, "_get_client", lambda: FakeClient(content))

        result = groq_prompts.classify_fault(FAILING_RULE)

        assert result["severity"] == "high"
        assert result["likely_compound"] is True
        assert result["one_line_summary"] == "bad type"
        assert result["elapsed_seconds"] >= 0

    def test_handles_extra_text_around_json(self, monkeypatch):
        content = 'Sure, here you go:\n{"severity": "low", "likely_compound": false, "one_line_summary": "minor"}\nHope that helps.'
        monkeypatch.setattr(groq_prompts, "_get_client", lambda: FakeClient(content))

        result = groq_prompts.classify_fault(FAILING_RULE)

        assert result["severity"] == "low"
        assert result["likely_compound"] is False

    def test_handles_malformed_response_gracefully(self, monkeypatch):
        monkeypatch.setattr(groq_prompts, "_get_client", lambda: FakeClient("not json at all"))

        result = groq_prompts.classify_fault(FAILING_RULE)

        assert result["severity"] is None
        assert result["likely_compound"] is None
        assert result["one_line_summary"] is None
