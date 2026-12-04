import inspect
import re
from collections.abc import Callable, Generator
from pathlib import Path
from typing import cast

import pytest
from wikitextprocessor.parserfns import PARSER_FUNCTIONS

from wikidict import context

LUA_MODULE = """
local p = {}
function p.title(frame)
    return mw.title.getCurrentTitle().text
end
function p.const(frame)
    return "const"
end
function p.error(frame)
    error("boom")
end
function p.expand(frame)
    return frame:expandTemplate{ title = frame.args[1] }
end
return p
"""

PAGES = [
    # Pure templates
    ("Modèle:Static", 10, "s-{{{1}}}"),
    ("Modèle:Outer", 10, "[{{Static|a}}]"),
    # Uses the current word
    ("Modèle:Page", 10, "{{PAGENAME}}"),
    # Dynamic calls
    ("Modèle:Dynamic", 10, "{{ {{{1}}} }}"),
    ("Modèle:Invoke", 10, "{{#invoke:{{{1}}}|{{{2}}}|{{{3|}}}}}"),
    ("Modèle:Wrapper", 10, "<{{Dynamic|Page}}>"),
    ("Modèle:LuaTitle", 10, "({{Invoke|M|title}})"),
    ("Modèle:LuaConst", 10, "({{Invoke|M|const}})"),
    ("Modèle:LuaError", 10, "({{Invoke|M|error}})"),
    ("Modèle:LuaExpand", 10, "({{Invoke|M|expand|Page}})"),
    ("Module:M", 828, LUA_MODULE),
]


@pytest.fixture
def ctx(tmp_path: Path) -> Generator[context.Context]:
    db = tmp_path / "pages-20260101.sqlite"
    builder = context.Context(db, "fr", db_already_setup=False)
    for title, namespace_id, body in PAGES:
        builder.new_page(title, namespace_id, body, None)
    builder.close()

    ctx = context.Context(db, "fr")
    yield ctx
    ctx.close()


def expand(ctx: context.Context, word: str, wikitext: str) -> str:
    ctx.new_word(word)
    return ctx.expand(wikitext, "fr")


@pytest.mark.parametrize(
    "wikitext, expected",
    [
        ("{{Page}}", "{word}"),
        ("{{Wrapper}}", "<{word}>"),
        ("{{LuaTitle}}", "({word})"),
        ("{{LuaExpand}}", "({word})"),
    ],
)
def test_current_word_is_never_cached(ctx: context.Context, wikitext: str, expected: str) -> None:
    for word in ("chat", "chien", "chat"):
        assert expand(ctx, word, wikitext) == expected.format(word=word)
    assert wikitext not in ctx._cache


def test_nested_cache(ctx: context.Context) -> None:
    assert expand(ctx, "chat", "{{Outer|1}}") == "[s-a]"
    assert not ctx.nested_cache_hits

    # Another top-level call, with the same nested `{{Static|a}}` call
    assert expand(ctx, "chien", "{{Outer|2}}") == "[s-a]"
    assert ctx.nested_cache_hits == 1


def test_module_function_not_reading_the_title(ctx: context.Context) -> None:
    """`Module:M` has a function reading the current word, but `p.const()` does not."""
    assert expand(ctx, "chat", "{{LuaConst}}") == "(const)"
    assert expand(ctx, "chien", "{{LuaConst}}") == "(const)"
    assert "{{LuaConst}}" in ctx._cache


def test_errors_are_never_cached(ctx: context.Context) -> None:
    """A cache hit would not raise the errors again, and the faulty text would not be skipped."""
    for word in ("chat", "chien"):
        assert "Lua execution error" in expand(ctx, word, "{{LuaError}}")
        assert ctx.get_and_clean_errors()
    assert "{{LuaError}}" not in ctx._cache


def test_title_parser_functions_are_tracked() -> None:
    """Every parser function reading the page title must be listed in `TITLE_PARSER_FUNCTIONS`, or be constant."""
    # The NAMESPACE family reads the title too, but rendered words are all in the main namespace
    namespace_only = {"NAMESPACE", "NAMESPACENUMBER", "SUBJECTSPACE", "TALKSPACE", "ARTICLESPACE"}
    reading_title = set()
    for name, value in PARSER_FUNCTIONS.items():
        # Some are `(function, accepts named arguments)`
        func = cast(Callable[..., str], value[0] if isinstance(value, tuple) else value)
        if re.search(r"\b(?:ctx|wtp)\.title\b", inspect.getsource(inspect.unwrap(func))):
            reading_title.add(name)
    assert reading_title
    # The `…E` variants (`PAGENAMEE`…) read it indirectly, by calling `pagename_fn()` & co, and are tracked too
    assert reading_title - namespace_only <= set(context.TITLE_PARSER_FUNCTIONS)
