from __future__ import annotations

import atexit
import logging
import os
import re
from collections.abc import Callable, Generator
from functools import lru_cache, wraps
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Any, cast

import wikitextprocessor
import wikitextprocessor.luaexec
import wikitextprocessor.wikidata
from rich.cells import cell_len
from wikitextprocessor.common import MAGIC_RE_PATTERN
from wikitextprocessor.dumpparser import add_default_templates
from wikitextprocessor.interwiki import init_interwiki_map
from wikitextprocessor.luaexec import initialize_lua
from wikitextprocessor.parserfns import PARSER_FUNCTIONS

from . import constants, lang, parse, utils
from .namespaces import namespaces

# Thread-local storage for per-process contexts
_contexts: dict[int, Context] = {}
_lock = Lock()

# To print all Lua warnings & errors:
#    DEBUG_LUA=2 python -m wikidict LOCALE --render
DEBUG_LUA = int(os.getenv("DEBUG_LUA", "0")) > 1

# To time every template expansion, and print a table sorted by the total time spent when the run ends:
#    DEBUG_TEMPLATES_PERF=1 python -m wikidict LOCALE --render >perf.log
#    DEBUG_TEMPLATES_PERF=1 python -m wikidict LOCALE --get-word=WORD
#    DEBUG_TEMPLATES_PERF=1 python -m pytest tests/test_ja.py
DEBUG_TEMPLATES_PERF = "DEBUG_TEMPLATES_PERF" in os.environ

# Template name → [calls, cached calls, total time in seconds]
type TemplatesPerf = dict[str, list[float]]
_templates_perf: TemplatesPerf = {}

# Remove greedy methods we do not need
wikitextprocessor.Wtp.debug = lambda *_, **__: None  # type: ignore[method-assign]
wikitextprocessor.Wtp.note = lambda *_, **__: None  # type: ignore[method-assign]
wikitextprocessor.Wtp.warning = lambda *_, **__: None  # type: ignore[method-assign]

log = logging.getLogger(__name__)

# Number of words inserted at once while building the database
WORDS_BATCH_SIZE = 10_000

# Nested templates expansions are cached by (name, arguments), up to that many characters per process
NESTED_CACHE_MAX_CHARS = 20_000_000
# Nested template calls being expanded are tracked, up to that many entries per process
NESTED_CACHE_MAX_ENTRIES = 200_000

# Parser functions & magic words reading the current page title, with their max number of arguments to do so.
# The NAMESPACE family is not tracked: rendered words are all in the main namespace, so it is constant.
TITLE_PARSER_FUNCTIONS = {
    "BASEPAGENAME": 0,
    "FULLPAGENAME": 0,
    "FULLPAGENAMEE": 0,
    "PAGENAME": 0,
    "PAGENAMEE": 0,
    "ROOTPAGENAME": 0,
    "ROOTPAGENAMEE": 0,
    "SUBPAGENAME": 0,
    "TALKPAGENAME": 0,
    "localurl": 0,
    "#rel2abs": 1,
}

# Incremented every time wikitextprocessor reads the current page title, see `_track_title_reads()`
_title_reads = 0


def _title_read() -> None:
    global _title_reads
    _title_reads += 1


def _track_title_reads() -> None:
    """Count every read of the current page title by wikitextprocessor, at any depth.

    An expansion that did not read it cannot depend on the current word, whatever the templates & modules
    it went through, even the ones called dynamically (`{{ {{{1}}} }}`, `frame:expandTemplate{title = name}`,
    `require(name)`).

    It must run before the Lua runtime is initialized, as it binds those Python functions once.
    """
    if getattr(_track_title_reads, "done", False):
        return

    def parser_function(name: str, max_args: int) -> Callable[..., str]:
        func = cast(Callable[..., str], PARSER_FUNCTIONS[name])

        @wraps(func)
        def wrapper(ctx: wikitextprocessor.Wtp, fn_name: str, args: list[str], expander: Callable[[str], str]) -> str:
            if len(args) <= max_args:
                _title_read()
            return func(ctx, fn_name, args, expander)

        return wrapper

    for name, max_args in TITLE_PARSER_FUNCTIONS.items():
        PARSER_FUNCTIONS[name] = parser_function(name, max_args)

    # Lua: `mw.title.getCurrentTitle()`, and Wikibase functions about the current page
    get_current_title = wikitextprocessor.luaexec.get_current_title
    get_entity_id = wikitextprocessor.luaexec.mw_wikibase_getEntityIdForCurrentPage
    get_entity = wikitextprocessor.wikidata.mw_wikibase_getEntity

    def lua_get_current_title(wtp: wikitextprocessor.Wtp) -> str:
        _title_read()
        return get_current_title(wtp)

    def lua_get_entity_id(wtp: wikitextprocessor.Wtp) -> str | None:
        _title_read()
        return get_entity_id(wtp)

    def lua_get_entity(wtp: wikitextprocessor.Wtp, item_id: str | None) -> Any:
        if item_id is None:
            _title_read()
        return get_entity(wtp, item_id)

    wikitextprocessor.luaexec.get_current_title = lua_get_current_title
    wikitextprocessor.luaexec.mw_wikibase_getEntityIdForCurrentPage = lua_get_entity_id
    wikitextprocessor.wikidata.mw_wikibase_getEntity = lua_get_entity
    _track_title_reads.done = True  # type: ignore[attr-defined]


_track_title_reads()


class Context:
    def __init__(self, db: Path, locale: str, *, db_already_setup: bool = True) -> None:
        self.snapshot = db.stem.split("-", 1)[-1]
        self.ctx = wikitextprocessor.Wtp(
            db,
            extension_tags={"phonos": {"content": ["phrasing"]}},
            lang_code=locale,
            parser_function_aliases=constants.PARSER_FUNCTIONS_ALIASES.get(locale, {}),
            project="wiktionary",
            quiet=True,
            quiet_output=not DEBUG_LUA,
            template_override_funcs={
                "flexion": lambda _: "",
                "rev-flexion": lambda _: "",
                **lang.template_overrides[locale],  # type: ignore[dict-item]
            },
        )

        initialize_lua(self.ctx)

        # Tweak SQLite behavior
        execute = self.ctx.db_conn.execute
        # When the database is built from scratch (`--parse`), all pages are inserted in one big transaction:
        # in WAL mode, its commit copies the whole database into the WAL, and every read that follows has to
        # go through it. Crash-safety is useless there, as a failed parse is simply run again, so pages are
        # written straight into the database file. WAL is restored on close.
        self._bulk_load = not db_already_setup
        self._pending_words: list[tuple[str, str | None, str | None]] = []
        if self._bulk_load:
            execute("PRAGMA journal_mode = MEMORY;")
            execute("PRAGMA synchronous = OFF;")
        else:
            execute("PRAGMA journal_mode = WAL;")
            execute("PRAGMA synchronous = NORMAL;")
        execute("PRAGMA busy_timeout = 5000;")
        execute("PRAGMA cache_size = 1000000000;")
        execute("PRAGMA temp_store = memory;")

        if db_already_setup:
            self._cache: dict[str, str] = {}
            self._nested_cache: dict[tuple[str, tuple[tuple[str | int, str], ...]], str] = {}
            self._nested_cache_chars = 0
            # Template call → (title reads, errors) when its expansion started
            self._nested_starts: dict[tuple[str, tuple[tuple[str | int, str], ...]], tuple[int, int]] = {}
            self.nested_cache_hits = 0
        else:
            init_interwiki_map(self.ctx)
            add_default_templates(self.ctx)

    def close(self) -> None:
        if self._bulk_load:
            self.flush_words()
            # Leave the database in WAL mode, as expected by the multiprocess `--render`
            self.ctx.db_conn.commit()
            self.ctx.db_conn.execute("PRAGMA journal_mode = WAL;")
        self.ctx.close_db_conn()

    def expand(self, wikitext: str, locale: str) -> str:
        if DEBUG_TEMPLATES_PERF:
            return self._timed_expand(wikitext, locale)
        return self._expand(wikitext, locale)

    def _timed_expand(self, wikitext: str, locale: str) -> str:
        cached = wikitext in self._cache
        start = perf_counter()
        try:
            return self._expand(wikitext, locale)
        finally:
            elapsed = perf_counter() - start
            stats = _templates_perf.setdefault(template_name(wikitext), [0, 0, 0.0])
            stats[0] += 1
            stats[1] += cached
            stats[2] += elapsed

    def _expand(self, wikitext: str, locale: str) -> str:
        if wikitext.startswith("{{rev-flexion"):
            return ""
        # Empty expansions are cached too
        if (cached := self._cache.get(wikitext)) is not None:
            return cached
        start = (_title_reads, self._errors_count())
        expanded = clean_html_output(self._expand_with_nested_cache(wikitext), locale)
        # Never cache an expansion that read the current word, nor one that raised errors: a cache hit would not
        # raise them again, and the faulty text would be kept instead of being skipped (see `utils.process_templates()`)
        if (_title_reads, self._errors_count()) == start:
            self._cache[wikitext] = expanded
        return expanded

    def _expand_with_nested_cache(self, wikitext: str) -> str:
        """Expand, reusing the expansions of nested templates already called with the same arguments.

        A nested expansion is cached only when it did not read the current page title (see `_track_title_reads()`),
        did not raise errors, and does not contain magic cookies (they are only valid for the current page).
        """
        return self.ctx.expand(
            wikitext,
            quiet=True,
            template_fn=self._nested_cache_get,
            post_template_fn=self._nested_cache_set,
        )

    def _errors_count(self) -> int:
        return len(self.ctx.errors) + len(self.ctx.wiki_notices)

    def _nested_cache_get(self, name: str, args: dict[str | int, str]) -> str | None:
        key = (name, tuple(sorted(args.items(), key=lambda kv: str(kv[0]))))
        if (cached := self._nested_cache.get(key)) is not None:
            self.nested_cache_hits += 1
            return cached
        # Empty expansions do not call `_nested_cache_set()`, so their entries are never removed
        if len(self._nested_starts) >= NESTED_CACHE_MAX_ENTRIES:
            self._nested_starts.clear()
        self._nested_starts[key] = (_title_reads, self._errors_count())
        return None

    def _nested_cache_set(self, name: str, args: dict[str | int, str], expanded: str) -> None:
        key = (name, tuple(sorted(args.items(), key=lambda kv: str(kv[0]))))
        if (
            self._nested_starts.pop(key, None) == (_title_reads, self._errors_count())
            and not MAGIC_RE_PATTERN.search(expanded)
            and 'class="error"' not in expanded
        ):
            size = len(name) + sum(len(value) for value in args.values()) + len(expanded)
            if self._nested_cache_chars + size > NESTED_CACHE_MAX_CHARS:
                self._nested_cache.clear()
                self._nested_cache_chars = 0
            self._nested_cache[key] = expanded
            self._nested_cache_chars += size

    def translate_requires(self, current_value: str, new_value: str) -> None:
        """Translate Lua inline module imports.

        Example with the JA dictionary:
            - `require "Module:xxx"` → `require "モジュール:xxx"`
            - `require("Module:xxx")` → `require("モジュール:xxx")`
            - `loadData("Module:xxx")` → `loadData("モジュール:xxx")`
        """
        search = f'"{current_value}:'
        replace = f'"{new_value}:'
        like = f"%{search}%"
        query = "UPDATE pages SET body = REPLACE(body, ?, ?) WHERE namespace_id = 828 AND body LIKE ?"
        self.ctx.db_conn.execute(query, (search, replace, like))
        self.ctx.db_conn.commit()

    def set_empty_body(self, prefix: str, suffix: str) -> None:
        """Empty the body of targeted templates/modules.
        Useful to get rid of categories or interlinks we won't use. This will also allow to cache more data.

        Example in the HU dictionary, all `Sablon:LANG-links` templates are lists of links using a lot the current word.
        We do not use them, and they would prevent caching caller templates.
        """
        self.ctx.db_conn.execute(f"""
            UPDATE pages
               SET body = ''
             WHERE title LIKE '{prefix}%'
               AND title LIKE '%{suffix}'
        """)
        self.ctx.db_conn.commit()

    def cleanup_modules(self, pattern: str, repl: str) -> None:
        """Clean-up modules names, and redirections."""
        self.ctx.db_conn.execute(f"""
            UPDATE pages
               SET title = REPLACE(title, "{pattern}", "{repl}"),
                   redirect_to = REPLACE(redirect_to, "{pattern}", "{repl}")
             WHERE namespace_id = 828
        """)
        self.ctx.db_conn.commit()

    def cleanup_templates(self, pattern: str, repl: str) -> None:
        """Clean-up template names, and redirections."""
        self.ctx.db_conn.execute(f"""
            UPDATE OR IGNORE pages
               SET title = REPLACE(title, "{pattern}", "{repl}"),
                   redirect_to = REPLACE(redirect_to, "{pattern}", "{repl}")
             WHERE namespace_id = 10
        """)
        self.ctx.db_conn.commit()

    def save_pre_expanded_words(self, words: list[tuple[str, str]]) -> None:
        self.ctx.db_conn.executemany("UPDATE pages SET body = ? WHERE title = ?", words)
        self.ctx.db_conn.commit()

    def fetch_words(self) -> Generator[tuple[str, str]]:
        yield from self._scan("SELECT title, body FROM pages WHERE namespace_id = 0 AND redirect_to IS NULL")

    def fetch_redirections(self) -> Generator[tuple[str, str]]:
        yield from self._scan("SELECT title, redirect_to FROM pages WHERE namespace_id = 0 AND redirect_to IS NOT NULL")

    def _scan(self, query: str) -> Generator[tuple[str, str]]:
        """Yield the rows of a query reading the whole words table.

        Every page is read once, so the page cache is shrunk to SQLite's default meanwhile: with the big one set
        for template lookups, the whole table would stay in memory (gigabytes), and closing the connection does
        not give that memory back to the system.
        """
        self.flush_words()
        execute = self.ctx.db_conn.execute
        cache_size = execute("PRAGMA cache_size;").fetchone()[0]
        execute("PRAGMA cache_size = -2000;")
        try:
            yield from execute(query)
        finally:
            execute(f"PRAGMA cache_size = {cache_size};")

    def get_and_clean_errors(self) -> list[str]:
        everything = self.ctx.to_return()
        errors = [error["msg"] for error in everything["errors"]] + [
            error["msg"] for error in everything["wiki_notices"]
        ]
        self.ctx.errors.clear()
        return errors

    def get_word(self, title: str) -> str:
        self.flush_words()
        query = "SELECT body FROM pages WHERE namespace_id = 0 AND title = ?"
        return str(self.ctx.db_conn.execute(query, (title,)).fetchone()[0])

    def get_word_count(self) -> int:
        self.flush_words()
        query = "SELECT count(*) FROM pages WHERE namespace_id = 0"
        return int(self.ctx.db_conn.execute(query).fetchone()[0])

    def new_page(self, title: str, namespace_id: int, body: str | None, redirect_to: str | None) -> None:
        if self._bulk_load and namespace_id == 0:
            # Words are most of the pages: insert them in batches, the same way `Wtp.add_page()` would
            title = title.removeprefix("Main:")
            self._pending_words.append((title, body, redirect_to))
            if len(self._pending_words) >= WORDS_BATCH_SIZE:
                self.flush_words()
            return

        model = "Scribunto" if namespace_id == 828 else "wikitext"
        self.ctx.add_page(title, namespace_id, body=body, model=model, redirect_to=redirect_to)

    def flush_words(self) -> None:
        """Insert the words pending from `new_page()`, to call before reading the database."""
        if not self._pending_words:
            return
        self.ctx.db_conn.executemany(
            """INSERT INTO pages (title, namespace_id, body, redirect_to, need_pre_expand, model)
            VALUES (?, 0, ?, ?, 0, 'wikitext')
            ON CONFLICT(title, namespace_id) DO UPDATE SET
            body=excluded.body, redirect_to=excluded.redirect_to,
            need_pre_expand=excluded.need_pre_expand, model=excluded.model""",
            self._pending_words,
        )
        self._pending_words.clear()

    def new_word(self, word: str) -> None:
        self.ctx.start_page(word)


def get_ctx() -> Context:
    pid = os.getpid()
    try:
        return _contexts[pid]
    except KeyError as exc:
        msg = f"Context not initialized for process {pid}. Call init() before using the context."
        raise RuntimeError(msg) from exc


def setup_modules_db(locale: str, *, db_already_setup: bool = True) -> bool:
    lang_src, _ = utils.guess_locales(locale, use_log=False)
    source_dir = parse.get_source_dir(lang_src)
    if not (input_file := parse.get_latest_dump_file(source_dir)):
        print("No dump found. Run with --download first ... ")
        return False

    snapshot = input_file.stem[6:14]
    assert len(snapshot) == 8 and snapshot.isdigit(), repr(snapshot)
    db_path = parse.get_output_file(source_dir, snapshot)
    db_path.parent.mkdir(exist_ok=True)
    init(db_path, lang_src, db_already_setup=db_already_setup)
    return True


def init(db: Path, locale: str, *, db_already_setup: bool = True) -> None:
    if (pid := os.getpid()) in _contexts:
        return

    with _lock:
        _contexts[pid] = Context(db, locale, db_already_setup=db_already_setup)
        atexit.register(lambda: close_ctx(pid))


def close_ctx(pid: int | None = None) -> None:
    with _lock:
        if ctx := _contexts.pop(pid or os.getpid(), None):
            ctx.close()


def reset(locale: str, *, db_already_setup: bool = True) -> bool:
    close_ctx()
    return setup_modules_db(locale, db_already_setup=db_already_setup)


def get_then_clear_errors() -> list[str]:
    return get_ctx().get_and_clean_errors()


def get_word(title: str) -> str:
    return get_ctx().get_word(title)


def get_word_count() -> int:
    return get_ctx().get_word_count()


def new_page(title: str, namespace_id: int, body: str | None, redirect_to: str | None) -> None:
    get_ctx().new_page(title, namespace_id, body, redirect_to)


def new_word(word: str) -> None:
    get_ctx().new_word(word)


def expand(wikitext: str, locale: str) -> str:
    ctx = get_ctx()
    return ctx.expand(wikitext, locale)


# Template calls, heading lines, and parts not transcluded, in a template body
_RE_TEMPLATE_CALL = re.compile(r"\{\{\s*([^{}|#<>\[\]\n]+?)\s*(?=[|}])")
_RE_HEADING = re.compile(r"(?m)^[ \t]*=+[^=\n].*?=+[ \t]*$")
_RE_NOT_TRANSCLUDED = re.compile(r"(?s)<noinclude>.*?</noinclude>|<!--.*?-->")


def analyze_templates(locale: str) -> None:
    """
    Flag the templates to expand before finding the sections (see `pre_expand()`): those writing headings,
    those calling them, and `lang.pre_expand_templates`. It is done by `Wtp.analyze_templates()`, and saved
    in the `need_pre_expand` column.
    """
    namespace = lang.template_trans[locale]
    namespaces = {namespace, "Template"}
    is_skipped = re.compile(pattern).search if (pattern := lang.pre_expand_skipped[locale]) else None

    def check_template(wtp: wikitextprocessor.Wtp, page: Any) -> tuple[set[str], bool]:
        """The templates a template calls (names without the namespace), and whether it writes headings."""
        if is_skipped and is_skipped(page.title):
            return set(), False
        if page.redirect_to:
            # A redirect "calls" its target: the flag of the target goes up to the callers of the redirect
            return {page.redirect_to.split(":", 1)[-1]}, False
        body = _RE_NOT_TRANSCLUDED.sub("", page.body or "")
        used = set()
        for name in _RE_TEMPLATE_CALL.findall(body):
            name = name.replace("_", " ").strip().removeprefix("safesubst:").removeprefix("subst:")
            if ":" in name:
                prefix, name = name.split(":", 1)
                if prefix.strip() not in namespaces:
                    continue  # A parser function, or another namespace
            if name := name.strip():
                used.add(name)
        return used, bool(_RE_HEADING.search(body))

    this_ctx = get_ctx()
    this_ctx.flush_words()
    wtp = this_ctx.ctx
    wtp.analyze_templates(check_template)

    # The templates to expand whatever they contain (`GLOB` is case-sensitive, `*` matches any text)
    template_ns_id = wtp.NAMESPACE_DATA["Template"]["id"]
    wtp.db_conn.executemany(
        "UPDATE pages SET need_pre_expand = 1 WHERE namespace_id = ? AND title GLOB ?",
        [(template_ns_id, f"{namespace}:{name}") for name in lang.pre_expand_templates[locale]],
    )
    wtp.db_conn.commit()


def pre_expand(wikitext: str) -> str:
    """Expand only the templates flagged by `analyze_templates()`, and everything they call."""
    # Modules called by the page itself (boxes, like `{{#invoke:0Infobox_gene|…}}`) are not needed: do not run them
    wikitext = wikitext.replace("\n{{#invoke:", "\n{{\0#invoke:")
    if wikitext.startswith("{{#invoke:"):
        wikitext = "{{\0" + wikitext[2:]
    expanded = str(get_ctx().ctx.expand(wikitext, pre_expand=True, quiet=True)).replace("{{\0#invoke:", "{{#invoke:")
    # Errors raised in the parts that will be dropped (like translations) must not skip the word's definitions
    get_then_clear_errors()
    return expanded


def pre_expand_word(word: str, wikitext: str, locale: str) -> str:
    """
    The wikitext of a word, with the templates writing its structure expanded (see `pre_expand()`).
    It is done once for all by `--parse`, whatever the language of the words to render.
    """
    new_word(word)
    return clean_html_output(pre_expand(wikitext), locale)


def template_name(wikitext: str) -> str:
    """The name of the template (or of the module & function) called by a wikitext, for the performance report.

    >>> template_name("{{fr-rég|pron=a|s=b}}")
    'fr-rég'
    >>> template_name("{{ lien }}")
    'lien'
    >>> template_name("{{#invoke:str|gsub|a|b|c}}")
    '#invoke:str|gsub'
    >>> template_name("plain text")
    '(not a template)'
    """
    if not wikitext.startswith("{{"):
        return "(not a template)"
    parts = wikitext[2:].removesuffix("}}").split("|", 2)
    if parts[0].strip().startswith("#invoke:") and len(parts) > 1:
        return f"{parts[0].strip()}|{parts[1].strip()}"
    return parts[0].strip()


def pop_templates_perf() -> TemplatesPerf:
    """Return then clear the timings of this process (used by `--render` workers to send them to the parent)."""
    if not _templates_perf:
        return {}
    perf = _templates_perf.copy()
    _templates_perf.clear()
    return perf


def merge_templates_perf(perf: TemplatesPerf) -> None:
    for name, (calls, cached, elapsed) in perf.items():
        stats = _templates_perf.setdefault(name, [0, 0, 0.0])
        stats[0] += calls
        stats[1] += cached
        stats[2] += elapsed


def format_templates_perf(perf: TemplatesPerf) -> str:
    """
    >>> print(format_templates_perf({"a": [2, 1, 0.5], "b": [1, 0, 1.5]}))
    Template   Calls   Cached   Total (s)   Avg (ms)   Share
    b              1        0       1.500   1500.000   75.0%
    a              2        1       0.500    250.000   25.0%
    TOTAL          3        1       2.000    666.667  100.0%
    """
    total_calls = sum(int(calls) for calls, _, _ in perf.values())
    total_cached = sum(int(cached) for _, cached, _ in perf.values())
    total_time = sum(elapsed for _, _, elapsed in perf.values()) or 1.0
    rows = [
        (name, int(calls), int(cached), elapsed)
        for name, (calls, cached, elapsed) in sorted(perf.items(), key=lambda kv: kv[1][2], reverse=True)
    ]
    rows.append(("TOTAL", total_calls, total_cached, sum(elapsed for _, _, elapsed in perf.values())))
    # Pad on the display width, as CJK characters take 2 columns in a terminal
    width = max(cell_len("Template"), *(cell_len(name) for name, *_ in rows))
    lines = [f"Template{' ' * (width - cell_len('Template'))}   Calls   Cached   Total (s)   Avg (ms)   Share"]
    lines.extend(
        f"{name}{' ' * (width - cell_len(name))} {calls:>7,} {cached:>8,} {elapsed:>11.3f} {elapsed / calls * 1000:>10.3f} {elapsed / total_time:>7.1%}"
        for name, calls, cached, elapsed in rows
    )
    return "\n".join(lines)


def _print_templates_perf() -> None:
    if _templates_perf:
        print(
            f"\nTemplates expansion timings (DEBUG_TEMPLATES_PERF), sorted by total time:\n{format_templates_perf(_templates_perf)}"
        )


if DEBUG_TEMPLATES_PERF:
    atexit.register(_print_templates_perf)


_TEMPLATE_SUFFIXES_TO_EMPTY_HU = [
    # Categories
    "cattoc",
    "cattoc-full",
    "-cat",
    "-categorize",
    "-categoryTOC",
    "-categoryTOC/full",
    "categoryTOC-Arabic",
    "categoryTOC-Persian",
    "categoryTOC-Urdu",
    "categoryTOC-Devanagari",
    # Links
    "-link",
    "-links",
    "-links-root",
    "-linkscript",
    # Reference needed, it includes FULLPAGENAME
    "rfdef",
    # Others
    "tryWikiData",
    "tryWikiDataRU",
]


def adapt_templates(locale: str) -> int:
    this_ctx = get_ctx()
    this_ctx.flush_words()

    ctx = this_ctx.ctx
    total = 0

    for template, adapter in lang.template_adapters[locale].items():
        if not (page := ctx.get_page(template)):
            log.error("Module/Template not found in the database: %r", template)
            continue

        assert page.body  # For Mypy

        if (new_body := adapter(page.body)) == page.body:
            log.info("Module/Template body unchanged: %r", template)
            continue

        ctx.add_page(
            template,
            page.namespace_id,
            body=new_body,
            model=page.model,
            need_pre_expand=page.need_pre_expand,
            redirect_to=page.redirect_to,
        )
        total += 1

    match locale:
        case "hu":
            from .lang.hu import template_trans

            for suffix in _TEMPLATE_SUFFIXES_TO_EMPTY_HU:
                this_ctx.set_empty_body(f"{template_trans}:", suffix)

            # All references pointing to external links and using the current word (e.g. `Sablon:R:en:dict.cc`)
            this_ctx.set_empty_body(f"{template_trans}:R:", "")
        case "ja":
            from .lang.ja import module_trans

            this_ctx.translate_requires("Module", module_trans)
        case "jbo":
            from .lang.jbo import template_trans

            this_ctx.cleanup_templates(f"{template_trans}:", "")
        case "ko":
            from .lang.ko import module_trans

            this_ctx.translate_requires("Module", module_trans)
        case "la":
            from .lang.la import module_trans

            this_ctx.cleanup_modules(f"{module_trans}:", "")
        case "mg":
            this_ctx.cleanup_templates("Modèle:", "")

    return total


def all_namespaces(locale: str) -> str:
    all_namespaces_ = set()
    for namespace in namespaces[locale] + namespaces["en"]:
        all_namespaces_.add(namespace)
        all_namespaces_.add(namespace.lower())
    return "|".join(iter(all_namespaces_))


@lru_cache(maxsize=256)
def _get_file_namespace_re(locale: str) -> re.Pattern[str]:
    # Text between simple brackets: [1], [1-3], [sic]. When exactly two ] follow the text, they close the file instead.
    brackets = r"\[[^][]*+\](?!\](?!\]))"

    return re.compile(
        # Courtesy of Casimir et Hippolyte & Wiktor Stribiżew from https://stackoverflow.com/q/79006887/1117028
        rf"""(?x)
        # Match [[
        \[\[

        # Namespace followed by :
        (?:{all_namespaces(locale)}):

        # Match any chars other than [ and ], or any ] that is not immediately followed with another ], or a [
        # that is not immediately followed with [ or a text + ]
        [^][]*(?:](?!])[^][]*|\[(?!\[|{brackets[2:]})[^][]*)*

        # Match zero or more occurrences of either [+text+], or strings between [[ and ]] and then any chars
        # other than [ and ], or any ] that is not immediately followed with another ], or a [ that is not immediately
        # followed with [ or a text + ]
        (?:(?:{brackets}|\[\[[^][]*(?:](?!])[^][]*|\[(?!\[)[^][]*)*\]\])[^][]*(?:](?!])[^][]*|\[(?!\[|{brackets[2:]})[^][]*)*)*

        # Match ]]
        ]]
        """
    )


RE_COMMENTS = re.compile(r"<!--[\s\S]*?-->")
RE_REFERENCES = re.compile(r"<references[^>]++>[\s\S]*?</references>")
RE_REF_COLON = re.compile(r"<ref:[^>]++>++")
RE_REF_SELF_CLOSE = re.compile(r"<ref[^/>]++/>")
RE_REF_BLOCK = re.compile(r"<+ref[^>]*/?>[\s\S]*?(?:</\s*ref[^>]*>|$)")
RE_PARAM_DEFAULT = re.compile(r"\{\{\{[^{}|]*+\|([^{}]*+)\}\}\}")


def clean_html_input(code: str, locale: str) -> str:
    r"""
    >>> clean_html_input("[[Fichier:Blason ville fr Petit-Bersac 24.svg|vignette|120px|'''Base''' d’or ''(sens héraldique)'']][[something|else]]", "fr")
    '[[something|else]]'
    >>> clean_html_input("[[File:Sarcoscypha_coccinea,_Salles-la-Source_(Matthieu_Gauvain).JPG|vignette|Pézize écarlate]][[something|else]]", "en")
    '[[something|else]]'
    >>> clean_html_input("[[File:1864 Guernesey 8 Doubles.jpg|thumb|Pièce de 8 doubles (île de [[Guernesey]], 1864).]][[something|else]]", "en")
    '[[something|else]]'
    >>> clean_html_input("[[fil:ISO 7010 E002 new.svg|thumb|right|160px|piktogram nødudgang]][[something|else]]", "da")
    '[[something|else]]'
    >>> clean_html_input("[[Catégorie:Localités d’Afrique du Sud en français]][[something|else]]", "fr")
    '[[something|else]]'
    >>> clean_html_input("[[Archivo:Striped_Woodpecker.jpg|thumb|[1] macho.]][[something|else]]", "es")
    '[[something|else]]'
    >>> clean_html_input("[[Archivo:Mezquita de Córdoba - Celosía 006.JPG|thumb|[1]]][[something|else]]", "es")
    '[[something|else]]'
    >>> clean_html_input("[[Archivo:Casa Colonial en Bahareque, Manzana 074, El Cerrito, Valle, Colombia 04.jpg|thumb|[1-3]]][[something|else]]", "es")
    '[[something|else]]'
    >>> clean_html_input("[[Archivo:a.jpg|thumb|[1, 2] b [sic] [[c]] [3a]]][[something|else]]", "es")
    '[[something|else]]'
    >>> clean_html_input("[[Archivo:a.jpg|thumb|b [1-3]][[something|else]]", "es")
    '[[something|else]]'
    >>> clean_html_input("[[Archivo:Diagrama bicicleta.svg|400px|miniaturadeimagen|'''Partes de una bicicleta:'''<br>\n[[asiento]] o [[sillín]], [[cuadro]]{{-sub|8}}, [[potencia]], [[puño]]{{-sub|4}}, [[cuerno]], [[manubrio]], [[telescopio]], [[horquilla]], [[amortiguador]], [[frenos]], [[tijera]], [[rueda]], [[rayos]], [[buje]], [[llanta]], [[cubierta]], [[válvula]], [[pedal]], [[viela]], [[cambio]], [[plato]]{{-sub|5}} o [[estrella]], [[piñón]], [[cadena]], [[tija]], [[tubo de asiento]], [[vaina]].]]\n\n[[something|else]]", "es")
    '\n\n[[something|else]]'
    >>> clean_html_input("[[File:Karwats.jpg|thumb|A scourge ''(noun {{senseno|en|whip}})'' [[exhibit#Verb|exhibited]] in a [[museum#Noun|museum]].]][[something|else]]", "en")
    '[[something|else]]'
    >>> clean_html_input("[[w:Burattino|Burattino]]", "it")
    '[[w:Burattino|Burattino]]'
    >>> clean_html_input("[[en:propedeutici]]", "it")
    '[[en:propedeutici]]'

    >>> clean_html_input("<!-- {{sco}} -->", "fr")
    ''
    >>> clean_html_input("<!--<i>sco</i> -->", "fr")
    ''
    >>> clean_html_input("<!--\nsco\n-->", "it")
    ''

    >>> clean_html_input("* {{IPA|en|/pɹoʊ/<q:obsolete><ref:{{R:Critical Pronouncing Dictionary|section=principles|page=37}}>}}", "en")
    '* {{IPA|en|/pɹoʊ/<q:obsolete>}}'

    >>> clean_html_input("<ref name=oed/>Modelled<ref>Gerhard</ref> English<ref name=oed>Press.</ref>", "en")
    'Modelled English'
    >>> clean_html_input('From {{uder|en|la|Augeas}} {{suffix|en||an}}. {{w|Augeas}} is a figure in Greek mythology whose stables were never cleaned until {{w|Hercules}} was given the task of cleaning them.<ref name="AT">\n''Ariadne’s Thread: A Guide to International Tales Found in Classical Literature'' by William F. Hansen (2002; [http://www.cornellpress.cornell.edu/cup_detail.taf?ti_id=3674 Cornell University Press]; {{ISBN|9780801475726}}, 9780801436703), [http://books.google.co.uk/books?id=ezDlXl7gP9oC&pg=PA160&dq=%22Augean+stables%22&ei=ZAtOSoPJIY6-yQTn9ezvAg page 160]<br>  ''Herakles Cleans the Augean Stables''<br>  One of the best-known stories attached to Herakles tells how in one day he removed the dung from King Augeias’s cattle yard, which had not been cleaned in years.</ref>', "en")
    'From {{uder|en|la|Augeas}} {{suffix|en||an}}. {{w|Augeas}} is a figure in Greek mythology whose stables were never cleaned until {{w|Hercules}} was given the task of cleaning them.'
    >>> clean_html_input("<ref>{{Import:CFC}}</ref>", "en")
    ''
    >>> clean_html_input("<ref>{{Import:CFC}}</ref>bla bla bla <ref>{{Import:CFC}}</ref>", "en")
    'bla bla bla '
    >>> clean_html_input("<ref>{{Lit-Pfeifer: Etymologisches Wörterbuch|A=8}}, Seite 1551, Eintrag „Wein“<br />siehe auch: {{Literatur | Online=zitiert nach {{GBS|uEQtBgAAQBAJ|PA76|Hervorhebung=Wein}} | Autor=Corinna Leschber| Titel=„Wein“ und „Öl“ in ihren mediterranen Bezügen, Etymologie und Wortgeschichte | Verlag=Frank & Timme GmbH | Ort= | Jahr=2015 | Seiten=75–81 | Band=Band 24 von Forum: Rumänien, Culinaria balcanica, herausgegeben von Thede Kahl, Peter Mario Kreuter, Christina Vogel | ISBN=9783732901388}}.", "en")
    ''
    >>> clean_html_input('<ref name="CFC" />', "en")
    ''
    >>> clean_html_input('<ref name="CFC">{{Import:CFC}}</ref>', "en")
    ''
    >>> clean_html_input('<ref name="CFC">{{CFC\\n|foo}}</ref>', "en")
    ''
    >>> clean_html_input("<ref>D'après ''Dictionnaire du tapissier : critique et historique de l’ameublement français, depuis les temps anciens jusqu’à nos jours'', par J. Deville, page 32 ({{Gallica|http://gallica.bnf.fr/ark:/12148/bpt6k55042642/f71.image}})</ref>", "en")
    ''
    >>> clean_html_input("<ref:{{R:fr:TLFi}}<<name:tlfi>>>", "en")
    ''
    >>> clean_html_input("<ref>", "en")
    ''
    >>> clean_html_input("</ref>", "en")
    ''
    >>> clean_html_input('<ref name="Marshall 2001"><sup>he</sup></ref>', "en")
    ''
    >>> clean_html_input('a<references></references>b', "fr")
    'ab'
    >>> clean_html_input('a<references>xcv</references>b', "fr")
    'ab'

    >>> clean_html_input("# {{lb|en|<<transitive>> or (obsolete) <<reflexive>>}} to [[ask]] politely, to say [[please]]", "en")
    '# {{lb|en|<<transitive>> or (obsolete) <<reflexive>>}} to [[ask]] politely, to say [[please]]'

    >>> clean_html_input("{{Фам ru {{{тип|}}}\n|основа={{{основа|}}}\n}}", "ru")
    '{{Фам ru \n|основа=\n}}'
    >>> clean_html_input("{{#if:{{{1|}}}|}} {{{Participio|dado}}}", "ru")
    '{{#if:|}} dado'
    >>> clean_html_input("{{{этим1}}} {{{1|{{PAGENAME}}}}}", "ru")
    '{{{этим1}}} {{{1|{{PAGENAME}}}}}'
    """

    # [[File:...|...]] → ''
    code = _get_file_namespace_re(locale).sub("", code)

    # HTML comments (multiline supported)
    # <!-- foo --> → ''
    code = RE_COMMENTS.sub("", code)

    # <references>...</references> → ''
    code = RE_REFERENCES.sub("", code)

    # <ref:...> → ''
    code = RE_REF_COLON.sub("", code)

    # <ref name="CFC"/> → ''
    code = RE_REF_SELF_CLOSE.sub("", code)

    # <ref>foo → ''
    # <ref>foo</ref> → ''
    # <ref name="CFC">{{Import:CFC}}</ref> → ''
    # <ref name="CFC"><tag>...</tag></ref> → ''
    code = RE_REF_BLOCK.sub(lambda m: m[0] if m[0].startswith("<<") else "", code)

    # <ref> → ''
    # </ref> → ''
    if "<ref>" in code or "</ref>" in code:
        code = code.replace("<ref>", "").replace("</ref>", "")

    # A template parameter left on a page shows its default value, as on MediaWiki
    # {{{тип|}}} → ''
    if "{{{" in code:
        code = RE_PARAM_DEFAULT.sub(r"\1", code)

    return code


RE_INTER_PROJECT = re.compile(r'<span class="interProject[^>]++>[^<]*+</span>')
RE_NBSP_LINK = re.compile(r"&nbsp;\[\[:[^\]]++\]\]")
RE_NBSP_SUP = re.compile(r"&nbsp;<sup[^>]*+>→&nbsp;\w++</sup>|<sup[^>]*+>&nbsp;→&nbsp;\w++</sup>")
# [DE] Footnotes (`{{Üt|ru|щеня}}`, `{{gM}}`), and missing transliterations (`{{Üt|el|φῶς|}}`)
RE_FOOTNOTES_DE = re.compile(r"\[\[[^\[\]|]*+\|<sup>☆</sup>\]\]|<sup>\[\[[^\[\]|]*+\|☆\]\]</sup>|&nbsp;\(\)")
# The space is outside of the template when it is expanded alone: `as {{m|ms-old|tr=vulan}}`
RE_MISSING_TERM = re.compile(r"[ ]?+<small>\[(?:script needed|Term\?)\]</small>")
RE_NOWIKI = re.compile(r"<nowiki[^>]++>")
# Several labels are separated by a comma being in its own span
RE_SPAN_ITALIC = re.compile(
    r'<span class="(?:ib-content|label)[^>]++>((?:[^<]|<span class="ib-comma[^>]*+>[^<]*+</span>)*+)</span>'
)
RE_ETYTREE = re.compile(r'(?s)<div class="etytree[^>]*+>.*?</ul>')
# The style is the one shared by all the templates crediting a source: `{{OED}}`, `{{Ф}}`, `{{Источники}}`...
# (a span may be nested when several sources are credited, and the last one is not always closed)
RE_SOURCES_RU = re.compile(
    r'<span style="font-size:80%; color:darkgreen;">Использован(?:[^<]|<(?!/?span)|<span[^>]*+>[^<]*+</span>)*+(?:</span>|$)'
)
RE_STRIP_TAGS = re.compile(r"</?(?:a|bdi|cite|div|em|li|ol|p|span|strong|templatestyles|ul)[^>]*+>")
RE_CLEAN_ATTRS = re.compile(r"<(b|dl|i|small|sub|sup)\s++[^>]*+>")


def clean_html_output(html: str, locale: str) -> str:
    """
    >>> clean_html_output('<span class="ib-brac">(</span><span class="ib-content">masculí</span><span class="ib-brac">)</span>', "ca")  # AFI
    '(<i>masculí</i>)'
    >>> clean_html_output('<span class="ib-content label-content">correlative<span class="ib-comma label-comma">,</span>&#32;literary</span>', "en")  # ahora
    '<i>correlative,&#32;literary</i>'

    >>> clean_html_output('<div class="mw-content-ltr mw-parser-output" lang="en" dir="ltr"><p><span class="form-of-definition use-with-mention"><a href="/wiki/Appendix:Glossary#abbreviation" title="Appendix:Glossary">Abbreviation</a> of <span class="form-of-definition-link"><i class="Latn mention" lang="en"><a href="/wiki/Acre#English" title="Acre">Acre</a></i></span></span>: a <a href="/wiki/state" title="state">state</a> of <span class="Latn" lang="en"><a href="/wiki/Brazil#English" title="Brazil"><b some="attr">Brazil</a></b></span>\\n</p></div>', "en")
    'Abbreviation of <i>Acre</i>: a state of <b>Brazil</b>'
    >>> clean_html_output('<span class="interProject">[[w:Acanthis (mythology)|Wikipedia ]]</span>', "en")  # Acanthis
    ''
    >>> clean_html_output('<em title=Grabowski></em>', "eo")  # kaskedo
    ''
    >>> clean_html_output('<templatestyles src="definición impropia/styles.css" />', "eo")  # -acho
    ''
    >>> clean_html_output('&nbsp;[[:en:Special:Search/volley|<sup class="dewikttm">→&nbsp;en</sup>]][[Kategorie:Übersetzungen (Englisch)]]', "de")  # hüpfen
    ''
    >>> clean_html_output('&nbsp;<sup>→&nbsp;en</sup>', "de")  # hüpfen
    ''
    >>> clean_html_output('&nbsp;<sup style="color:slategray;">→&nbsp;en</sup>', "de")  # hüpfen
    ''
    >>> clean_html_output('bāraq)<sup>&nbsp;→&nbsp;he</sup>', "de")  # Barak
    'bāraq)'
    >>> clean_html_output('λίθος&nbsp;(lithos[[w:DIN 1460|<sup>☆</sup>]]), វត្ត&nbsp;()', "de")  # Lithium, Wat
    'λίθος&nbsp;(lithos), វត្ត'
    >>> clean_html_output('([[männlich]]e<sup>[[Hilfe:Generisches Maskulinum|☆]]</sup>)', "de")  # Cellist
    '([[männlich]]e)'
    >>> clean_html_output('<nowiki />', "da")  # ABC
    ''
    >>> clean_html_output("Possibly from Pictish <small>[Term?]</small>", "en")  # Dull
    'Possibly from Pictish'
    >>> clean_html_output("<small>[script needed]</small>[[Category:Requests for native script for Old Malay terms|BULAN]] (vulan)", "en")  # bulan
    '(vulan)'
    >>> clean_html_output('<templatestyles src="Module:etymon/styles.css" /><div class="etytree NavFrame" data-etytree-height="8" data-etytree-width="2"><div class="NavHead"><div>Etymology tree</div></div><div class="NavContent"><div class="etytree-body"><div class="etytree-branch-group"><div class="etytree-branch"><div class="etytree-block"><span class="etyl">English</span> <span class="etytree-term"><i class="Latn mention" lang="en">[[:astonish#English|astonish]]</i></span></div><span class="etytree-branch-left"></span></div><div class="etytree-branch"><div class="etytree-block"><span class="etyl">Proto-Indo-European</span> <span class="etytree-term"><i class="Latn mention" lang="ine-pro">[[:Reconstruction&#58;Proto-Indo-European&#47;-mn̥|&#42;-mn̥]]</i></span></div><span class="etytree-connector-vertical"></span><div class="etytree-block"><span class="etyl">Proto-Indo-European</span> <span class="etytree-term"><i class="Latn mention" lang="ine-pro">[[:Reconstruction&#58;Proto-Indo-European&#47;-mn̥tom|&#42;-mn̥tom]]</i></span></div><span class="etytree-connector-vertical"></span><div class="etytree-block"><span class="etyl">Proto-Italic</span> <span class="etytree-term"><i class="Latn mention" lang="itc-pro">[[:Reconstruction&#58;Proto-Italic&#47;-mentom|&#42;-mentom]]</i></span></div><span class="etytree-connector-vertical"></span><div class="etytree-block"><span class="etyl">Latin</span> <span class="etytree-term"><i class="Latn mention nowrap" lang="la">[[:-mentum#Latin|-mentum]]</i></span></div><span class="etytree-connector-vertical"></span><div class="etytree-block"><span class="etyl">Old French</span> <span class="etytree-term"><i class="Latn mention nowrap" lang="fro">[[:-ment#Old&#95;French&#58;&#95;nominal|-ment]]</i></span><span class="etytree-label-container"><span class="etytree-label">[[Appendix:Glossary#loanword|<abbr title="loanword">bor.</abbr>]]</span></span></div><span class="etytree-connector-vertical"></span><div class="etytree-block"><span class="etyl">Middle English</span> <span class="etytree-term"><i class="Latn mention nowrap" lang="enm">[[:-ment#Middle&#95;English|-ment]]</i></span></div><span class="etytree-connector-vertical"></span><div class="etytree-block"><span class="etyl">English</span> <span class="etytree-term"><i class="Latn mention nowrap" lang="en">[[:-ment#English|-ment]]</i></span></div><span class="etytree-branch-right"></span></div></div><span class="etytree-connector-vertical"></span><div class="etytree-block"><span class="etyl">English</span> <span class="etytree-term"><i class="Latn mention" lang="en"><strong class="selflink">astonishment</strong></i></span></div></div></div></div><ul class="etymonid" data-ety-tree-json="{ &quot;children&quot; : [ { &quot;terms&quot; : [ { &quot;children&quot; : [ ], &quot;lang_name&quot; : &quot;English&quot;, &quot;term&quot; : &quot;astonish&quot;, &quot;status&quot; : &quot;missing&quot;, &quot;lang&quot; : &quot;en&quot; }, { &quot;children&quot; : [ { &quot;terms&quot; : [ { &quot;children&quot; : [ { &quot;keyword_abbrev&quot; : &quot;bor.&quot;, &quot;keyword_label&quot; : &quot;[[Appendix:Glossary#loanword|Borrowed]] from&quot;, &quot;terms&quot; : [ { &quot;id&quot; : &quot;nominal&quot;, &quot;children&quot; : [ { &quot;terms&quot; : [ { &quot;children&quot; : [ { &quot;terms&quot; : [ { &quot;children&quot; : [ { &quot;terms&quot; : [ { &quot;children&quot; : [ { &quot;terms&quot; : [ { &quot;children&quot; : [ ], &quot;lang_name&quot; : &quot;Proto-Indo-European&quot;, &quot;term&quot; : &quot;*-mn̥&quot;, &quot;status&quot; : &quot;missing&quot;, &quot;lang&quot; : &quot;ine-pro&quot; } ], &quot;keyword_label&quot; : &quot;From&quot;, &quot;keyword&quot; : &quot;from&quot; } ], &quot;lang_name&quot; : &quot;Proto-Indo-European&quot;, &quot;term&quot; : &quot;*-mn̥tom&quot;, &quot;status&quot; : &quot;inline&quot;, &quot;lang&quot; : &quot;ine-pro&quot; } ], &quot;keyword_label&quot; : &quot;[[Appendix:Glossary#inherited|Inherited]] from&quot;, &quot;keyword&quot; : &quot;inherited&quot; } ], &quot;lang_name&quot; : &quot;Proto-Italic&quot;, &quot;term&quot; : &quot;*-mentom&quot;, &quot;status&quot; : &quot;inline&quot;, &quot;lang&quot; : &quot;itc-pro&quot; } ], &quot;keyword_label&quot; : &quot;[[Appendix:Glossary#inherited|Inherited]] from&quot;, &quot;keyword&quot; : &quot;inherited&quot; } ], &quot;lang_name&quot; : &quot;Latin&quot;, &quot;term&quot; : &quot;-mentum&quot;, &quot;status&quot; : &quot;ok&quot;, &quot;lang&quot; : &quot;la&quot; } ], &quot;keyword_label&quot; : &quot;[[Appendix:Glossary#inherited|Inherited]] from&quot;, &quot;keyword&quot; : &quot;inherited&quot; } ], &quot;status&quot; : &quot;ok&quot;, &quot;lang_name&quot; : &quot;Old French&quot;, &quot;term&quot; : &quot;-ment&quot;, &quot;lang&quot; : &quot;fro&quot; } ], &quot;keyword&quot; : &quot;bor&quot; } ], &quot;lang_name&quot; : &quot;Middle English&quot;, &quot;term&quot; : &quot;-ment&quot;, &quot;status&quot; : &quot;ok&quot;, &quot;lang&quot; : &quot;enm&quot; } ], &quot;keyword_label&quot; : &quot;[[Appendix:Glossary#inherited|Inherited]] from&quot;, &quot;keyword&quot; : &quot;inherited&quot; } ], &quot;lang_name&quot; : &quot;English&quot;, &quot;term&quot; : &quot;-ment&quot;, &quot;status&quot; : &quot;ok&quot;, &quot;lang&quot; : &quot;en&quot; } ], &quot;keyword_label&quot; : &quot;From&quot;, &quot;is_group&quot; : true, &quot;keyword&quot; : &quot;affix&quot; } ], &quot;lang_name&quot; : &quot;English&quot;, &quot;term&quot; : &quot;astonishment&quot;, &quot;status&quot; : &quot;ok&quot;, &quot;lang&quot; : &quot;en&quot; }" data-lang="en" data-title="astonishment"></ul>From <i class="Latn mention" lang="en">[[:astonish#English|astonish]]</i> + <i class="Latn mention nowrap" lang="en">[[:-ment#English|-ment]]</i>.[[Category:English terms suffixed with -ment|ASTONISHMENT]][[Category:English entries referencing missing etymons|ASTONISHMENT]][[Category:Pages with etymon|ASTONISHMENT]][[Category:English entries with etymon|ASTONISHMENT]][[Category:Pages with etymology trees|ASTONISHMENT]][[Category:English entries with etymology trees|ASTONISHMENT]][[Category:English entries with etymology texts|ASTONISHMENT]][[Category:Pages using etymon with no ID|ASTONISHMENT]]', "en") # astonishment
    'From <i>[[:astonish#English|astonish]]</i> + <i>[[:-ment#English|-ment]]</i>.'

    >>> clean_html_output('далее из праиндоевр. *gelt- «матка». <span style="font-size:80%; color:darkgreen;">Использованы материалы [[w:en:Online Etymology Dictionary|Online Etymology Dictionary]] Дугласа Харпера. [[Приложение:Список литературы|См. Список литературы]].</span>', "en")  # child
    'далее из праиндоевр. *gelt- «матка».'
    >>> clean_html_output('из польск. <span style="font-size:80%; color:darkgreen;">Использованы материалы <span style="font-size:80%; color:darkgreen;"> [[:w:Фасмер|словаря М.&nbsp;Фасмера]]</span>, <span style="font-size:80%; color:darkgreen;">словаря Duden</span>. [[Викисловарь:Список литературы|См. Список литературы]].</span> б', "ru")  # шуровать
    'из польск.  б'
    >>> clean_html_output('из лат. <span style="font-size:80%; color:darkgreen;">Использованы материалы Language History', "ru")  # hill
    'из лат.'
    """
    # Wipe out inter project links
    html = RE_INTER_PROJECT.sub("", html)
    html = RE_NBSP_LINK.sub("", html)
    html = RE_NBSP_SUP.sub("", html)
    html = RE_FOOTNOTES_DE.sub("", html)

    # Purge
    html = RE_MISSING_TERM.sub("", html)

    # Remove nowiki tags
    html = RE_NOWIKI.sub("", html)

    # Apply italic on labels
    html = RE_SPAN_ITALIC.sub(r"<i>\1</i>", html)

    # Remove etymology tree
    html = RE_ETYTREE.sub("", html)
    if '"etytree' in html:
        msg = "Etymology tree not properly removed."
        raise ValueError(msg)

    # [RU] Remove the credited sources (`locale` is the words one in bilingual dictionaries, so it cannot be checked)
    if "Использован" in html:
        html = RE_SOURCES_RU.sub("", html)

    # Remove those tags
    html = RE_STRIP_TAGS.sub("", html)
    if "<hr>" in html:
        html = html.replace("<hr>", "<br/>")

    # Clean-up attributes from those tags
    html = RE_CLEAN_ATTRS.sub(r"<\1>", html)

    # Remove unwanted categories
    return clean_html_input(html, locale).strip()
