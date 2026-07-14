"""Unit tests for the unified Gemini-then-Ollama narrative fallback."""

from ai import narrative_engine
from ai.prompts import gemini_prompts, ollama_prompts

FAILING_RULE = {
    "rule_id": 2, "name": "schema_existence", "stage": "bronze",
    "fault_category": "schema_mismatch", "success": False, "details": {},
}


class TestGenerateFixNarrative:
    def test_uses_gemini_when_it_succeeds(self, monkeypatch):
        monkeypatch.setattr(gemini_prompts, "generate_fix_narrative", lambda r: "gemini narrative")
        called_ollama = {"called": False}
        monkeypatch.setattr(
            ollama_prompts, "generate_fix_narrative",
            lambda r: called_ollama.update(called=True) or "ollama narrative",
        )

        narrative, source = narrative_engine.generate_fix_narrative(FAILING_RULE)

        assert narrative == "gemini narrative"
        assert source == "gemini"
        assert called_ollama["called"] is False

    def test_falls_back_to_ollama_when_gemini_fails(self, monkeypatch):
        def raise_error(r):
            raise RuntimeError("rate limited")
        monkeypatch.setattr(gemini_prompts, "generate_fix_narrative", raise_error)
        monkeypatch.setattr(ollama_prompts, "generate_fix_narrative", lambda r: "ollama narrative")

        narrative, source = narrative_engine.generate_fix_narrative(FAILING_RULE)

        assert narrative == "ollama narrative"
        assert source == "ollama"
