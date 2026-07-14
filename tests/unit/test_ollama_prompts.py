"""Unit tests for the Ollama local-fallback module.

Mocks requests entirely -- no live calls to a local Ollama server, so
these pass even on a machine without Ollama installed.
"""

import pytest
import requests

from ai.prompts import ollama_prompts

FAILING_RULE = {
    "rule_id": 2, "name": "schema_existence", "stage": "bronze",
    "fault_category": "schema_mismatch", "success": False,
    "details": {"details": {"mismatched": {"missing": ["category"]}}},
}


class FakeResponse:
    def __init__(self, status_code=200, json_data=None):
        self.status_code = status_code
        self._json_data = json_data or {}

    def json(self):
        return self._json_data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"status {self.status_code}")


class TestIsAvailable:
    def test_true_when_server_responds_200(self, monkeypatch):
        monkeypatch.setattr(ollama_prompts.requests, "get", lambda url, timeout: FakeResponse(200))
        assert ollama_prompts.is_available() is True

    def test_false_when_server_errors(self, monkeypatch):
        monkeypatch.setattr(ollama_prompts.requests, "get", lambda url, timeout: FakeResponse(500))
        assert ollama_prompts.is_available() is False

    def test_false_when_unreachable(self, monkeypatch):
        def raise_connection_error(url, timeout):
            raise requests.ConnectionError("refused")
        monkeypatch.setattr(ollama_prompts.requests, "get", raise_connection_error)
        assert ollama_prompts.is_available() is False


class TestGenerateFixNarrative:
    def test_rejects_a_passing_rule_result(self):
        passing_result = {**FAILING_RULE, "success": True}
        with pytest.raises(ValueError):
            ollama_prompts.generate_fix_narrative(passing_result)

    def test_returns_stripped_response_text(self, monkeypatch):
        monkeypatch.setattr(
            ollama_prompts.requests, "post",
            lambda url, json, timeout: FakeResponse(200, {"response": "  a local narrative  \n"}),
        )
        narrative = ollama_prompts.generate_fix_narrative(FAILING_RULE)
        assert narrative == "a local narrative"

    def test_raises_on_http_error(self, monkeypatch):
        monkeypatch.setattr(
            ollama_prompts.requests, "post",
            lambda url, json, timeout: FakeResponse(500, {}),
        )
        with pytest.raises(requests.HTTPError):
            ollama_prompts.generate_fix_narrative(FAILING_RULE)
