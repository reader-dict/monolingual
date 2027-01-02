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


def test_duplicated_definition_with_other_synonyms(monkeypatch: pytest.MonkeyPatch) -> None:
    """The synonyms of a duplicated definition go under that definition, not under the last one (RU: топление)."""
    pos_defs = ["топить", ["син.: топка"], "плавить", "топить", ["син.: затопление"]]
    monkeypatch.setattr(render, "find_section_definitions", lambda *_, **__: pos_defs)

    definitions = render.find_definitions("топление", {"Значение": [wtp.Section("")]}, "ru", "ru")
    assert definitions == {"Значение": ["топить", ["син.: топка", "син.: затопление"], "плавить"]}
