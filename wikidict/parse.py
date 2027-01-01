"""Parse and store raw Wiktionary data."""

from __future__ import annotations

import logging
import multiprocessing
import os
import re
import sys
from datetime import timedelta
from functools import partial
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING
from xml.sax.saxutils import unescape

import indexed_bzip2
from rich.progress import (
    BarColumn,
    FileSizeColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
    TotalFileSizeColumn,
    TransferSpeedColumn,
)

from . import constants, context, lang, utils
from .lang.da.langs import langs as langs_da

if TYPE_CHECKING:
    from collections.abc import Callable, Generator


log = logging.getLogger(__name__)

# Pages boundaries in the XML dump, and the size of the chunks read at once
XML_PAGE_START = b"  <page>\n"
XML_PAGE_END = b"  </page>\n"
XML_CHUNK_SIZE = 16 * 1024**2

# To list all words not taken into account with current head sections:
#    DEBUG_PARSE=1 python -m wikidict LOCALE --parse >out.log
DEBUG_PARSE = "DEBUG_PARSE" in os.environ


def init_worker(locale: str) -> None:
    if not context.setup_modules_db(locale):
        sys.exit(1)


def pre_expand_job(w: tuple[str, str], locale: str) -> tuple[str, str | None]:
    title, body = w
    try:
        return title, context.pre_expand_word(title, body, locale)
    except Exception:
        log.exception("ERROR with %r", title)
        return title, None


def pre_expand_words(locale: str) -> None:
    """
    Pre-expand all the words (see `context.pre_expand_word()`), and save them next to their raw wikitext.

    It is done once here, rather than by each `--render`: until then, the headings are not there to find
    which words to render, so every `--render` would pre-expand all the words.
    """
    if not context.setup_modules_db(locale):
        return

    ctx = context.get_ctx()
    words = list(ctx.fetch_words())
    done: list[tuple[str, str]] = []

    if multiprocessing.get_start_method(allow_none=True) != "spawn":
        multiprocessing.set_start_method("spawn", force=True)

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold blue]{task.description}"),
        BarColumn(complete_style="green", finished_style="bold green"),
        TaskProgressColumn(),
        MofNCompleteColumn(),
        TextColumn("•"),
        TimeElapsedColumn(),
    ) as progress:
        task = progress.add_task(f"[cyan][{locale.upper()}-{locale.upper()}] Pre-expanding words", total=len(words))

        with multiprocessing.Pool(initializer=init_worker, initargs=(locale,)) as pool:
            for title, body in pool.imap_unordered(
                partial(pre_expand_job, locale=locale),
                words,
                chunksize=constants.WORKER_CHUNK_SIZE,
            ):
                progress.advance(task)

                if body is None:
                    continue

                done.append((body, title))
                if len(done) >= context.WORDS_BATCH_SIZE:
                    ctx.save_pre_expanded_words(done)
                    done.clear()

        if done:
            ctx.save_pre_expanded_words(done)
            done.clear()

        progress.update(
            task,
            description=f"[magenta][{locale.upper()}-{locale.upper()}] Pre-expanded words [green]✓[/green]",
        )

    context.close_ctx()


def xml_iter_parse(file: Path, locale: str) -> Generator[str]:
    """Efficient XML parsing for big files, read straight from the BZ2 dump."""
    lang_src, lang_dst = utils.guess_locales(locale, use_log=False)
    # The progress is based on the compressed data consumed, as the uncompressed size is unknown
    file_size = file.stat().st_size

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold blue]{task.description}"),
        BarColumn(complete_style="green", finished_style="bold green"),
        TaskProgressColumn(),
        TextColumn("•"),
        FileSizeColumn(),
        TextColumn("/"),
        TotalFileSizeColumn(),
        TextColumn("•"),
        TransferSpeedColumn(),
        TextColumn("•"),
        TimeElapsedColumn(),
        TextColumn("•"),
        TimeRemainingColumn(),
    ) as progress:
        task = progress.add_task(f"[cyan][{lang_src.upper()}-{lang_dst.upper()}] Parsing {file.name}", total=file_size)

        # Read big binary chunks and look for page boundaries with `bytes.find()`, which is much faster
        # than iterating over text lines. Only the content of each page is decoded.
        # A page cut at the end of a chunk is kept in the buffer and completed with the next chunk.
        # The decompression runs in parallel threads (much faster than the `bz2` module on multi-stream dumps),
        # while the pages are processed.
        with indexed_bzip2.open(file, parallelization=os.cpu_count() or 1) as fh:
            reader = fh.raw.bz2reader
            buffer = b""
            while chunk := fh.read(XML_CHUNK_SIZE):
                buffer += chunk
                pos = 0
                while (start := buffer.find(XML_PAGE_START, pos)) != -1 and (
                    end := buffer.find(XML_PAGE_END, start)
                ) != -1:
                    yield buffer[start + len(XML_PAGE_START) : end].decode("utf-8")
                    pos = end + len(XML_PAGE_END)
                buffer = buffer[pos:]
                # `tell_compressed()` is a position in bits
                progress.update(task, completed=reader.tell_compressed() // 8)

        # Final update to ensure we show 100%
        progress.update(
            task,
            completed=file_size,
            description=f"[magenta][{lang_src.upper()}-{lang_dst.upper()}] Parsed {file.name} [green]✓[/green]",
        )


class MatcherHasMatched(Exception): ...


def get_title(element: str) -> str:
    """Return the raw (still escaped) title of the XML `element`, or an empty string."""
    if (start := element.find("<title>")) == -1 or (end := element.find("</title>", start)) == -1:
        return ""
    return element[start + len("<title>") : end]


def get_redirect(element: str) -> str | None:
    """Return the raw (still escaped) redirection target of the XML `element`, if any.

    Same as searching `<redirect title="([^"]++)" />` before `<revision`, with plain string searches.
    """
    if (end := element.find("<revision")) == -1:
        return None
    pos = 0
    while (start := element.find('<redirect title="', pos, end)) != -1:
        target_start = start + len('<redirect title="')
        if (quote := element.find('"', target_start, end)) == -1:
            return None
        if quote > target_start and quote + len('" />') <= end and element.startswith('" />', quote):
            return element[target_start:quote]
        pos = start + 1
    return None


def get_text(element: str) -> str | None:
    """Return the raw (still escaped) text of the XML `element`, possibly empty, or `None` if there is none.

    Same as searching `<text[^>]*+>(.*?)</text>`, with plain string searches.
    """
    if (start := element.find("<text")) == -1 or (tag_end := element.find(">", start)) == -1:
        return None
    if (end := element.find("</text>", tag_end + 1)) == -1:
        return None
    return element[tag_end + 1 : end]


def handle_matcher(title: str, prefix: str, element: str, namespace_id: int) -> None:
    """Store the page if its raw `title` is in the namespace named `prefix` (e.g. `"Module:"`)."""
    if (
        len(title) > len(prefix)
        and title.startswith(prefix)
        and not title.lower().endswith(constants.MODULES_TO_IGNORE)
    ):
        body, redirect_to = None, None
        if redirect := get_redirect(element):
            redirect_to = unescape(redirect, entities=constants.HTML_REPL_TITLE)
        elif (text := get_text(element)) is not None:
            body = unescape(text, entities=constants.HTML_REPL_BODY)
        if body or redirect_to:
            page = unescape(title, entities=constants.HTML_REPL_TITLE)
            context.new_page(page, namespace_id, body, redirect_to)
            raise MatcherHasMatched()


def xml_parse_element(
    element: str,
    module_prefix: str,
    template_prefix: str,
    appendix_prefix: str,
    *,
    is_monolingual: bool = False,
) -> tuple[str, str]:
    """Parse the XML `element` to retrieve interesting Wiktionary raw data.

    Prefixes are namespace names followed by a colon, e.g. `"Module:"`, as they appear in titles.
    """
    empty = "", ""

    # Extract the title once, instead of searching the whole page with a regex for each case below
    if not (raw_title := get_title(element)):
        return empty

    # A module, a template, or an appendix: all prefixes end with a colon, so a title without one is a word
    if ":" in raw_title:
        if is_monolingual:
            try:
                handle_matcher(raw_title, module_prefix, element, 828)
                handle_matcher(raw_title, template_prefix, element, 10)
                handle_matcher(raw_title, appendix_prefix, element, 100)
            except MatcherHasMatched:
                pass
        return empty

    # Word
    # Redirection
    if redirect := get_redirect(element):
        page = unescape(raw_title, entities=constants.HTML_REPL_TITLE)
        redirect_to = unescape(redirect, entities=constants.HTML_REPL_TITLE)
        context.new_page(page, 0, None, redirect_to)
        return empty

    # Actual word
    if (text := get_text(element)) is not None:
        return raw_title, text

    # No Wikicode; unfinished page; no interesting head section; a foreign word, or a module/template.
    return empty


RE_BG_TITLE_WITH_SPACES = re.compile(r"^\s*+\|?\s*+([A-ZА-Я0-9_]++(?:[ ]++[A-ZА-Я0-9_]++)*+)\s*+=\s*+(.*)$")
# `{{дп`, its parameters being on next lines
RE_BG_OPENED_TEMPLATE = re.compile(r"^(?!\}\}).*\{\{[^{}|]++\|?+\s*+$")


def preprocess_bg(body: str) -> str:
    lines: list[str] = []
    in_template = False
    in_nested_template = False
    main_title = ""
    current_section_title = None
    current_section_content: list[str] = []

    def flush_section() -> None:
        nonlocal current_section_title, current_section_content
        if not current_section_title:
            return

        if (title := current_section_title.lower()) not in {
            "id",  # word
            "език",  # language
            "тип",  # type
        } and current_section_content:
            lines.append(f"=={main_title}==" if title == "значение" else f"==={title}===")
            if (
                title == "значение"
                and len(current_section_content) == 1
                and not current_section_content[0].startswith("#")
            ):
                lines.append("# " + current_section_content[0])
            else:
                lines.extend(current_section_content)

        current_section_content.clear()
        current_section_title = None

    interesting_sections = tuple(
        [f"{{{{{tpl}" for tpl in [*lang.sections["bg"], "en-"]]
        + [f"{{{{ {tpl}" for tpl in [*lang.sections["bg"], "en-"]]
    )

    for raw_line in body.splitlines():
        if not (stripped_line := raw_line.strip()):
            continue

        # Handle text outside of templates
        if not in_template:
            if stripped_line.startswith("{{") and stripped_line.lower().startswith(interesting_sections):
                in_template = True
                main_title = stripped_line.lstrip("{ ").split("|", 1)[0].strip().lower().split("-", 1)[-1]
            else:
                lines.append(raw_line)
            continue

        # Templates written on several lines: their own `}}` does not close the main one
        if in_nested_template or RE_BG_OPENED_TEMPLATE.match(stripped_line):
            if not RE_BG_TITLE_WITH_SPACES.match(raw_line):
                # A single line, as definitions, and etymologies, are read line by line
                if in_nested_template:
                    (current_section_content if current_section_title else lines)[-1] += stripped_line
                else:
                    (current_section_content if current_section_title else lines).append(stripped_line)
                in_nested_template = not stripped_line.startswith("}}")
                continue
            in_nested_template = False

        # Handle template closing (even if followed immediately by another template on the same line, e.g. `}}{Форма|`)
        if stripped_line.startswith("}}"):
            flush_section()
            in_template = False
            if remainder := stripped_line[2:].strip():
                if remainder.startswith("{{") and remainder.lower().startswith(interesting_sections):
                    in_template = True
                    main_title = remainder.lstrip("{").split("|", 1)[0].strip().lower()
                else:
                    lines.append(remainder)
            continue

        # Match section titles allowing spaces (e.g., СРОДНИ ДУМИ)
        if section_match := RE_BG_TITLE_WITH_SPACES.match(raw_line):
            flush_section()
            current_section_title = section_match.group(1)
            if initial_value := section_match.group(2).strip():
                current_section_content.append(initial_value)
                in_nested_template = bool(RE_BG_OPENED_TEMPLATE.match(initial_value))
        else:
            if current_section_title is not None:
                current_section_content.append(raw_line)
            else:
                lines.append(raw_line)

    # Flush any remaining open section
    flush_section()

    return "\n".join(lines)


RE_CLEANUPS: dict[str, list[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]]]] = {
    "bg": [
        # `{{-bg-}}` → `={{-bg-}}=`
        (re.compile(r"(?m)^\{\{(-\w++-)\}\}"), "={{\\1}}="),
        # `={{-bg-}}={{...}}` → `={{-bg-}}=\n{{...}}`
        (re.compile(r"(?m)^(=\{\{-\w++-\}\}=)([^\n]++)"), "\\1\n\\2"),
    ],
    "da": [
        # `{{=da=}}` → `=={{da}}==`
        (re.compile(r"(?m)^\{\{=(\w+)=\}\}"), "=={{\\1}}=="),
        # Transform sub-locales into their own section to prevent mixing stuff
        # `{{-da-}}` → `=={{da}}==`
        # `{{-mul-}}` → `=={{mul}}==`
        (re.compile(rf"(?m)^\{{\{{-({'|'.join(langs_da)})-\}}\}}"), "=={{\\1}}=="),
    ],
    "de": [
        # `== CIA ({{Sprache|Deutsch}}) ==` → `== {{Sprache|Deutsch}} ==`
        # `== Frisbee{{(R)}} ({{Sprache|Deutsch}}) ==` → `== {{Sprache|Deutsch}} ==`
        (re.compile(r"(?m)^==(?!=)[^\n]*?\((\{\{Sprache\|[^}]++\}\})\)\s*=="), "== \\1 =="),
    ],
    "eu": [
        # `{{-eu-}}` → `==eu==`
        (re.compile(r"(?m)^\{\{-(\w+)-\}\}"), r"=={{\1}}=="),
        # `=== {{Izena}} ===` → `===izena===`
        (
            re.compile(r"(?m)^(=++)[ ]*+\{\{([^=]++)=++"),
            lambda m: f"{m[1]}{m[2].replace('{', '').replace('}', '').strip().lower()}{m[1]}",
        ),
    ],
    "la": [
        # `{{lingua2|la|Gaius Plinius Secundus}}` → `=={{-la-}}==`
        (re.compile(r"(?m)^\{\{lingua2\|([^|\n]++)[^\n]*+"), "=={{-\\1-}}=="),
    ],
    "nl": [
        # `{{=nld=}}` → `=={{nld}}==`
        (re.compile(r"(?m)^\{\{=(\w+)=\}\}"), "=={{\\1}}=="),
    ],
    "pl": [
        # `== piękny ({{język polski}}) ==` → `==polski==`
        (re.compile(r"(?m)^==[ ]*+[^(]*+\(\{\{język ([^}]++)\}\}\)[ ]*+=="), "==\\1=="),
        # `== a ({{użycie międzynarodowe}}) ==` → `==międzynarodowe==`
        (re.compile(r"(?m)^==[ ]*+[^(]*+\(\{\{użycie ([^}]++)\}\}\)[ ]*+=="), "==\\1=="),
    ],
    "ru": [
        # `= {{-ru-|WORD}} =` → `={{-ru-}}=`
        (re.compile(r"(?m)^=[ ]*+\{\{(-\w++-)\|[^}]++\}\}[ ]*+="), "={{\\1}}="),
    ],
    "tr": [
        # Lower all section titles to workaround regexp with unicode diacritics being lost.
        # See https://stackoverflow.com/q/79169550/1117028 for more details.
        (re.compile(r"(?m)^==[ {]*+(\w++)[} ]*+=="), lambda m: f"=={m[1].lower()}=="),
    ],
    "uk": [
        # `{{=uk=|{{PAGENAME}}}}` → `=uk=`
        (re.compile(r"(?m)^\{\{=(\w+)=\|\{\{PAGENAME\}\}\}\}"), "=\\1="),
        # `{{=uk=}}` → `=uk=`
        (re.compile(r"(?m)^\{\{=(\w+)=\}\}"), "=\\1="),
    ],
}
RE_BG_REDIR = re.compile(r"(?m)^\* \[\[([^\]]++)\]\]")
# `==漢字==`, `== [[漢字]] ==`
RE_JA_KANJI = re.compile(r"(?m)^==[ ]*+(?:漢字|\[\[漢字\]\])[ ]*+==")
RE_RU_REDIR = re.compile(r"#перенаправление\s*+\[\[([^\]]++)\]\]")


def preprocess(locale: str, title: str, body: str) -> str:
    body = body.strip()

    # First pass
    match locale:
        case "bg":
            # Redirections (`{{Пояснение|TITLE}}\n* [[BASE_FORM]]\n* [[BASE_FORM]]`)
            if body.startswith("{{Пояснение|") and (base_forms := RE_BG_REDIR.findall(body)):
                body = "={{-bg-}}=\n==съществително име=="
                for base_form in base_forms:
                    body += f"\n# {{{{flexion|{base_form}}}}}"
                return body

            # Catch single-line word (malformed)
            if body.count("\n") == 0:
                if not body.startswith(("{{бързо", "[[Категория")):
                    log.warning("Single-line word: %r", title)
                return ""
        case "ja":
            if "{{kanji header" in body:
                body = f"=={{{{kanji}}}}==\n{body}"
            body = RE_JA_KANJI.sub("=={{kanji}}==", body)

    # Second pass
    for pattern, rpl in RE_CLEANUPS.get(locale, []):
        body = pattern.sub(rpl, body)

    # Third pass
    match locale:
        case "bg":
            # Transform spaghetti templates into more structured data
            body = preprocess_bg(body)
        case "la":
            # `=={{int:wikt-affines}}==` → `==={{int:wikt-affines}}===`
            body = body.replace("=={{int:wikt-affines}}==", "==={{int:wikt-affines}}===", 1)

    return body


def process(file: Path, locale: str) -> bool:
    """Process the big XML file and retain only information we are interested in."""
    lang_src, lang_dst = utils.guess_locales(locale, use_log=False)

    utils.setup_logging(lang_src, lang_dst)

    log.info("Processing %s for destination lang %r ...", file, lang_dst)

    module_prefix = f"{lang.module_trans[lang_dst]}:"
    template_prefix = f"{lang.template_trans[lang_dst]}:"
    appendix_prefix = f"{lang.appendix_trans[lang_dst]}:"

    if is_monolingual := lang_src == lang_dst:
        context.setup_modules_db(locale, db_already_setup=False)

    for element in xml_iter_parse(file, locale):
        title, code = xml_parse_element(
            element,
            module_prefix,
            template_prefix,
            appendix_prefix,
            is_monolingual=is_monolingual,
        )
        if (
            not title
            or not code
            or title.startswith(
                (
                    "Titres non pris en charge/",  # FR
                    "Títulos não suportados/",  # PT
                    "Unsupported titles/",  # EN
                )
            )
        ):
            continue

        title = unescape(title, entities=constants.HTML_REPL_TITLE)
        if not (body := preprocess(lang_dst, title, unescape(code, entities=constants.HTML_REPL_BODY))):
            continue

        # [RU] Redirections (`#перенаправление [[REDIRECT_TO]]`)
        if lang_dst == "ru" and body.startswith("#перенаправление") and (m := RE_RU_REDIR.search(body)):
            context.new_page(title, 0, None, m.group(1))
            continue

        context.new_page(title, 0, body, None)

    if is_monolingual:
        with Progress(
            SpinnerColumn(),
            TextColumn("[bold blue]{task.description}"),
            BarColumn(complete_style="green", finished_style="bold green"),
            TaskProgressColumn(),
            MofNCompleteColumn(),
            TextColumn("•"),
            TimeElapsedColumn(),
        ) as progress:
            task = progress.add_task(f"[cyan][{lang_src.upper()}-{lang_dst.upper()}] Adapting templates", total=None)
            total = context.adapt_templates(lang_dst)
            progress.update(
                task,
                total=total,
                completed=total,
                description=f"[magenta][{lang_src.upper()}-{lang_dst.upper()}] Adapted templates [green]✓[/green]",
            )

        if lang.pre_expand[lang_dst]:
            context.analyze_templates(lang_dst)

    word_count = context.get_word_count()
    context.close_ctx()

    if is_monolingual and lang.pre_expand[lang_dst]:
        pre_expand_words(lang_dst)

    return word_count > 0


def get_latest_dump_file(source_dir: Path) -> Path | None:
    """Get the name of the last pages-*.xml.bz2 file."""
    files = list(source_dir.glob(f"pages-{'[0-9]' * 8}.xml.bz2"))
    return max(files) if files else None


def get_source_dir(lang_src: str) -> Path:
    return Path(os.getenv("CWD", "")) / "data" / lang_src


def get_output_file(source_dir: Path, snapshot: str) -> Path:
    return source_dir / f"pages-{snapshot}.sqlite"


def main(locale: str) -> int:
    """Entry point."""

    start = monotonic()
    lang_src, _ = utils.guess_locales(locale)

    source_dir = get_source_dir(lang_src)
    if not (input_file := get_latest_dump_file(source_dir)):
        log.error("No dump found. Run with --download first ... ")
        return 1

    ret = 0
    output = get_output_file(source_dir, input_file.name[6:14])
    if output.is_file():
        log.info("Already parsed into %s", output)
    elif not process(input_file, locale):
        ret = 1

    log.info("Parse done in %s!", timedelta(seconds=monotonic() - start))
    return ret
