import pytest
import wikitextparser as wtp

from wikidict import render


def test_shared_synonyms(monkeypatch: pytest.MonkeyPatch) -> None:
    """Different definitions can share the same synonyms, but duplicated definitions are still removed (ES-EN: ahora)."""
    synonyms = ["Synonym: ya"]
    pos_defs = ["now", synonyms, "just now", "very soon", synonyms, "now", synonyms]
    monkeypatch.setattr(render, "find_section_definitions", lambda *_, **__: pos_defs)

    definitions = render.find_definitions("ahora", {"Adverb": [wtp.Section("")]}, "en", "en")
    assert definitions == {"Adverb": ["now", synonyms, "just now", "very soon", synonyms]}
