from collections.abc import Callable

import pytest

from wikidict import context
from wikidict.render import parse_word

LANG = __name__.split("_", 1)[1]


@pytest.fixture(scope="module", autouse=True)
def setup_lua_ctx() -> None:
    assert context.reset(LANG)


def test_skip_variant(page: Callable[[str, str], str]) -> None:
    word = "informatikos"
    code = page(word, LANG)
    details = parse_word(word, code, LANG, force=True)
    assert not details


@pytest.mark.parametrize(
    ("word", "forms", "not_forms"),
    [
        # Stress marks in the table of forms
        ("respublika", ["respublikai", "respublikos", "respublikų"], ["respùblikos"]),
        ("vaikas", ["vaikai", "vaiko", "vaikų"], ["vaĩko"]),
        # The table of a masculine adjective ends with a link to the feminine form
        ("gražus", ["gražaus", "graži", "gražūs"], []),
        # The original word ("metas") has no page
        ("metai", ["metais", "metas", "metų"], ["ORPHAN"]),
        # Same page, but the original word of the 2 other tables ("lietas", and "lietęs") has no page
        ("lietus", ["lietaus", "lietūs"], ["'''lietus'''", "lietas", "lietusi"]),
    ],
)
def test_forms_tables(word: str, forms: list[str], not_forms: list[str], page: Callable[[str, str], str]) -> None:
    details = parse_word(word, page(word, LANG), LANG, force=True)
    assert details
    assert details.definitions
    assert set(forms) <= set(details.reverse_variants)
    assert set(not_forms).isdisjoint(details.reverse_variants)


def test_skip_feminine_form(page: Callable[[str, str], str]) -> None:
    assert not parse_word("graži", page("graži", LANG), LANG, force=True)
