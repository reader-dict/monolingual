"""Render templates from raw data."""

from __future__ import annotations

import logging
import multiprocessing
import os
import re
import sys
import warnings
from collections import OrderedDict, defaultdict
from datetime import timedelta
from functools import partial
from html import unescape
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, Any

import msgspec
import regex
import wikitextparser as wtp
import wikitextparser._spans
import wikitextparser._wikitext
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
)

from . import constants, context, lang, utils
from .stubs import Definition, Definitions, Word, Words

if TYPE_CHECKING:
    from collections.abc import Callable

    from .stubs import Definitions, SubDefinition

log = logging.getLogger(__name__)


# As stated in wikitextparser._spans.parse_pm_pf_tl():
#   If the byte_array passed to parse_to_spans contains n WikiLinks, then
#   this function will be called n + 1 times. One time for the whole byte_array
#   and n times for each of the n WikiLinks.
#
# We do not care about links, let's speed-up the all process by skipping the n times call.
# Doing that is a ~30% optimization.
wikitextparser._spans.WIKILINK_PARAM_FINDITER = lambda *_: ()

# The headings, as wikitextparser finds them in `WikiText.get_sections()`.
SECTION_HEADING_FINDITER = regex.compile(
    wikitextparser._wikitext.SECTION_HEADING, regex.DOTALL | regex.VERBOSE
).finditer


def get_sections(wikitext: wtp.WikiText, *, level: int, include_subsections: bool = True) -> list[wtp.Section]:
    """
    Return the same sections as `wikitext.get_sections(level=level, include_subsections=include_subsections)`.

    wikitextparser splits the whole text with a single `fullmatch`, whose lazy `.*?` is slow on long pages:
    for en, it took most of the time spent finding the sections. Here, only the headings are searched for.
    """
    shadow = wikitext._shadow
    headings = [(m.start(), len(m["equals"])) for m in SECTION_HEADING_FINDITER(shadow)]
    end_of_text = len(shadow)
    spans = []
    for idx, (start, heading_level) in enumerate(headings):
        if heading_level != level:
            continue
        # A section ends where the next one starts, or with the next one that is not one of its subsections
        end = next(
            (
                next_start
                for next_start, next_level in headings[idx + 1 :]
                if not include_subsections or next_level <= heading_level
            ),
            end_of_text,
        )
        spans.append((start, end))
    sections: list[wtp.Section] = wikitext._section_spans_to_sections(spans, shadow)
    return sections


Sections = dict[str, list[wtp.Section]]

# To list all unhandled sections:
#    DEBUG_SECTIONS=1 python -m wikidict LOCALE --render | sort -u >out.log
#
# To make words using a given section to fail:
#    DEBUG_SECTIONS="SECTION" python -m wikidict LOCALE --render
# Example with the RO dict, and the "{{unități}}" section:
#    DEBUG_SECTIONS="{{unități}}" python -m wikidict ro --render
DEBUG_SECTIONS = os.environ.get("DEBUG_SECTIONS", "0")

# To list all unhandled words:
#    DEBUG_EMPTY_WORDS=1 python -m wikidict LOCALE --render >out.log 2>&1
DEBUG_EMPTY_WORDS = "DEBUG_EMPTY_WORDS" in os.environ

# To log all words for each process in order to be able to catch problematic words in a second time:
#    DEBUG_LUA=1 python -m wikidict LOCALE --render > LOG_FILE 2>&1
#    tail -f LOG_FILE
#    (and when the ouput hangs, hit CTRL+C, multiple times if needed)
#    python log-analyzer.py LOG_FILE
DEBUG_LUA = int(os.getenv("DEBUG_LUA", "0")) > 0


# XXX_LOCALES
POS_TRANSLINGUAL = {
    # CA
    "{{-mul-}}",  # + DA, RU
    # DA
    "{{mul}}",
    "{{=mul=}}",  # + MG
    "tværsprogligt",
    # DE
    "{{sprache|international}}",
    # EN
    "translingual",
    # EO
    "multldingva",
    "translingva",
    "{{lingvo|mul}}",
    # FI
    "kansainvälinen",
    # FR
    "{{langue|conv}}",
    # JBO
    "sorbau",
    "{{bau|mul}}",
    # KO
    "국제",
    # NL
    "{{qtu}}",
    # PL
    "międzynarodowe",
    # PT
    "{{-mult-}}",
    # RO
    "{{limba|conv}}",
    # TH
    "ภาษาร่วม",
    # UK
    "mul",
    # ZH
    "跨語言",
}
INTERNATIONAL_POS = {
    "bg": "межд.",
    "ca": "int.",
    "cs": "mez.",
    "da": "int.",
    "de": "int.",
    "el": "διεθν.",
    "en": "intl.",
    "eo": "int.",
    "es": "int.",
    "eu": "naz.",
    "fi": "kv.",
    "fr": "int.",
    "hu": "nk.",
    "it": "int.",
    "ja": "国際",
    "jbo": "int.",
    "ko": "국제",
    "la": "int.",
    "lt": "tarpt.",
    "mg": "int.",
    "nl": "int.",
    "no": "int.",
    "pl": "międz.",
    "pt": "int.",
    "ro": "int.",
    "ru": "межд.",
    "sv": "int.",
    "th": "นานาชาติ",
    "tr": "ulusl.",
    "uk": "міжн.",
    "zh": "国际",
}
assert all(INTERNATIONAL_POS[l_] for l_ in lang._ALL_LOCALES)

POS_SYNONYMS = {
    "bg": "Синоними",
    "ca": "Sinònims",
    "cs": "Synonyma",
    "da": "Synonymer",
    "de": "Synonyme",
    "en": "Synonym",
    "eo": "Sinonimoj",
    "es": "Sinónimo",
    "eu": "Sinonimoak",
    "fi": "Synonyymi",
    "fr": "Synonymes",
    "hu": "Szinonimák",
    "it": "Sinonimi",
    "ja": "類義語",
    "ko": "유의어",
    "la": "Synonyma",
    "lt": "Sinonimai",
    "mg": "Dika-Mitovy",
    "nl": "Synoniemen",
    "no": "Synonymer",
    "pl": "Synonimy",
    "pt": "Sinónimo",
    "ro": "Sinonime",
    "ru": "Синонимы",
    "uk": "Синоніми",
    "zh": "同义词",
}
POS_NOTES = {
    "en": "Usage Note",
    # "ja": "用法",
    "nl": "Opmerkingen",
}
POS_UNWANTED = {
    "da": ["Decl"],
}


# A placeholder, also after the label of the synonyms: `(?)`, `<i>син.:</i>`, `<i>син.:</i> — ?`
RE_EMPTY_DEFINITION = re.compile(r"(?:<i>[^<>:]++:</i>)?+[\s.?()—–-]*+")


def is_empty(definition: str) -> bool:
    """
    >>> is_empty("")
    True
    >>> is_empty("(?)")
    True
    >>> is_empty("<i>син.:</i> — ?")
    True
    >>> is_empty("<i>син.:</i> &nbsp;")
    True
    >>> is_empty("<i>син.:</i> ;")
    False
    """
    return bool(RE_EMPTY_DEFINITION.fullmatch(unescape(definition)))


def fmt_genders(genders: list[str]) -> str:
    return "/".join(f"{g}." for g in genders)


def get_ignored_terms(lang_src: str, lang_dst: str) -> set[str]:
    ignored_terms = set(lang.definitions_to_ignore[lang_dst])
    ignored_terms.update(lang.variant_templates[lang_dst])
    return {term.lower() for term in ignored_terms}


def merge_definitions(target: list[Any], definitions: list[Any]) -> None:
    """Add the *definitions* missing from *target*, the sub-definitions staying under their own definition.

    >>> target = ["heating", ["syn.: a"], "other"]
    >>> merge_definitions(target, ["heating", ["syn.: a", "syn.: b"], "new", ["syn.: a"], "other", ["syn.: c"]])
    >>> target
    ['heating', ['syn.: a', 'syn.: b'], 'other', ['syn.: c'], 'new', ['syn.: a']]
    """
    # Where the sub-definitions of the current definition go
    sub_idx = 0
    for definition in definitions:
        if not isinstance(definition, list):
            if definition not in target:
                target.append(definition)
            sub_idx = target.index(definition) + 1
            continue
        if sub_idx == len(target) or not isinstance(target[sub_idx], list):
            target.insert(sub_idx, [])
        merge_definitions(target[sub_idx], definition)


def find_definitions(
    word: str,
    parsed_sections: Sections,
    lang_src: str,
    lang_dst: str,
    *,
    templates_status: list[tuple[str, str]] | None = None,
) -> Definitions:
    """Find all definitions, without eventual subtext."""
    definitions: defaultdict[str, list[Any]] = defaultdict(list)

    for pos, sections in parsed_sections.items():
        for section in sections:
            if pos_defs := find_section_definitions(
                word, section, lang_src, lang_dst, templates_status=templates_status
            ):
                merge_definitions(definitions[pos], pos_defs)

    # Remove unwanted POS
    for unwanted in POS_UNWANTED.get(lang_src, []):
        definitions.pop(unwanted, None)

    # Move synonyms below definitions
    if (pos_syn := POS_SYNONYMS.get(lang_src)) and pos_syn in definitions:
        definitions[pos_syn] = definitions.pop(pos_syn)

    # Move notes at the end
    if (pos_notes := POS_NOTES.get(lang_src)) and pos_notes in definitions:
        definitions[pos_notes] = definitions.pop(pos_notes)

    return OrderedDict(definitions)


def find_section_definitions(
    word: str,
    section: wtp.Section,
    lang_src: str,
    lang_dst: str,
    *,
    templates_status: list[tuple[str, str]] | None = None,
) -> list[Definition]:
    """Find definitions from the given *section*, with eventual sub-definitions."""
    definitions: list[Definition] = []

    if lang_src == "es" and str(section.title).lstrip().lower().startswith("forma"):
        return []

    ignored_terms = get_ignored_terms(lang_src, lang_dst)

    if lists := section.get_lists(pattern=lang.section_patterns[lang_dst]):
        for a_list in lists:
            for idx, code in enumerate(a_list.items):
                # Ignore some patterns
                if any(ignore_me in code.lower() for ignore_me in ignored_terms):
                    continue

                # Transform and clean the Wikicode
                definition = utils.process_templates(word, code, lang_dst, templates_status=templates_status)

                # Skip empty definitions
                if is_empty(definition):
                    continue

                # Keep the definition (duplicates are removed in `merge_definitions()`) ...
                definitions.append(definition)

                # ... And its eventual sub-definitions
                subdefinitions: list[SubDefinition] = []
                for sublist in a_list.sublists(i=idx, pattern=lang.sublist_patterns[lang_dst]):
                    if not (
                        items := [
                            item
                            for item in sublist.items
                            if item and not any(ignore_me in item.lower() for ignore_me in ignored_terms)
                        ]
                    ):
                        continue

                    if lang_src == "el":
                        # Only keep sublists specific to synonyms
                        if sublist.pattern == "#:":
                            items = [item for item in items if "{{συνων}}" in item]
                        elif sublist.pattern.endswith(":"):
                            continue

                    if lang_src in {"en", "sv"}:
                        # Only keep sublists specific to synonyms
                        if sublist.pattern == "#:":
                            items = [
                                item.replace("Thesaurus:", "")
                                for item in items
                                if "{{syn|" in item or "{{synonym" in item
                            ]
                        elif sublist.pattern.endswith(":"):
                            continue

                    if lang_src == "pt" and sublist.pattern == r"#\*":
                        # We want to keep sublists like "## ..." and "** ...", but not "#* ..."
                        continue

                    for idx2, subcode in enumerate(items):
                        subdefinition = utils.process_templates(
                            word, subcode, lang_dst, templates_status=templates_status
                        )
                        if is_empty(subdefinition):
                            continue

                        if subdefinition not in subdefinitions:
                            subdefinitions.append(subdefinition)

                        subsubdefinitions: list[str] = []
                        for subsublist in sublist.sublists(i=idx2, pattern=lang.sublist_patterns[lang_dst]):
                            if lang_src in {"en", "sv"} and subsublist.pattern.endswith(":"):
                                # Only keep sublists specific to synonyms, we do not yet check for them at the lower level
                                continue

                            for subsubcode in subsublist.items:
                                if (
                                    subsubdefinition := utils.process_templates(
                                        word,
                                        subsubcode,
                                        lang_dst,
                                        templates_status=templates_status,
                                    )
                                ) and subsubdefinition not in subsubdefinitions:
                                    subsubdefinitions.append(subsubdefinition)

                        if subsubdefinitions:
                            subdefinitions.append(subsubdefinitions)

                if subdefinitions:
                    definitions.append(subdefinitions)

    return definitions


def clean_etymologies(etyms: list[str], word: str, lang_src: str) -> list[str]:
    """Do not keep incomplete etymologies.

    >>> clean_etymologies(["Происходит от ??", "От англ. rock"], "рок", "ru")
    ['От англ. rock']
    >>> clean_etymologies(["Unknown"], "foo", "fr")
    ['Unknown']
    """
    if not etyms or lang_src not in {"el", "en", "es", "ru", "uk"}:
        return etyms

    useless = {
        "el": {f"<b>{word}</b> &lt;"},
        "en": {
            "Abbreviations.",
            "See",
            "See.",
            "See further at etymology 1.",
            "See the etymology of the corresponding lemma form.",
            "Variant forms.",
            "Unknown",
        },
        "es": {
            "<i>Si puedes, incorpórala: ver cómo</i>.",
        },
        "ru": {"??", "Из ??", "От", "От ??", "Происходит от", "Происходит от ??", "Происходит от&nbsp;??"},
        "uk": {"Від ?", "Від ??"},
    }.get(lang_src, set())
    return [etym for etym in etyms if etym not in useless]


def find_etymology(
    word: str,
    lang_src: str,
    lang_dst: str,
    parsed_section: wtp.Section,
    *,
    templates_status: list[tuple[str, str]] | None = None,
) -> list[Definition]:
    r"""Find the etymology.

    >>> _ = context.reset("fr")
    >>> context.new_word("kleñvel")

    >>> find_etymology("kleñvel", "fr", "fr", wtp.Section("== {{langue|fr}} ==\n=== {{S|étymologie}} ===\n: {{composé de|lang=br|klañv|-el|m=oui}}.\n: '''Kleñvel''' (''cleuell'', [[Catholicon#Nom_propre|Catholicon]] 1499)<ref>Albert {{pc|Deshayes}}, ''Dictionnaire étymologique du breton'', Douarnenez, Le Chasse-Marée, 2003, p. 396b.</ref>, v., tomber malade, de ''klañv'' + ''-el''.\n#* {{exemple | lang=br | klañvet eo}}"))
    ['Dérivé de <i>klañv</i>, avec le suffixe <i>-el</i>.', '<b>Kleñvel</b> (<i>cleuell</i>, Catholicon 1499)<ref>Albert Deshayes, <i>Dictionnaire étymologique du breton</i>, Douarnenez, Le Chasse-Marée, 2003, p. 396b.</ref>, v., tomber malade, de <i>klañv</i> + <i>-el</i>.']

    >>> _ = context.reset("sv")
    >>> context.new_word("Artur")

    >>> find_etymology("Artur", "sv", "sv", wtp.Section("==Svenska==\n===Substantiv===\n#:{{etymologi|Denna namnform kom till Sverige som namn via {{härledning|sv|la|Arthurus, Arturus}}, möjligen av kymriska ''[[arth]]'' (\"björn\"), av {{härledning|sv|cel-uce|*artos|björn}}.\nParallellt med det keltiska ursprunget har två andra teorier framförts: antingen av ett romerskt släktnamn (Artorius), och/eller ett nordiskt mansnamn, ''[[Arnþor]]'' (\"Arntor\"), sammansatt av ''Ar(i)n-'' (\"örn\") och ''‑tor'' (\"dunder, åska\").}}"))
    ['Denna namnform kom till Sverige som namn via latinska&nbsp;<i>Arthurus, Arturus</i>, möjligen av kymriska <i>arth</i> ("björn"), av urkeltiska&nbsp;<i>*artos</i>&nbsp;(”björn”).Parallellt med det keltiska ursprunget har två andra teorier framförts: antingen av ett romerskt släktnamn (Artorius), och/eller ett nordiskt mansnamn, <i>Arnþor</i> ("Arntor"), sammansatt av <i>Ar(i)n-</i> ("örn") och <i>‑tor</i> ("dunder, åska").']
    """

    def get_items(patterns: tuple[str, ...], *, skip: tuple[str, ...] | None = None) -> list[str]:
        items: list[str]
        try:
            items = parsed_section.get_lists(pattern=patterns)[0].items
        except IndexError:
            items = [parsed_section.contents]
        else:
            if skip:
                items = [item for item in items if not item.lstrip().lower().startswith(skip)]
        return items

    match lang_src:
        case "bg":
            items = [line.lstrip("#:") for line in parsed_section.contents.splitlines()]
        case "cs":
            items = [
                line.lstrip(":;#*")
                for line in parsed_section.contents.splitlines()
                if not line.startswith(("{{", "}}"))
            ]
        case "da":
            items = get_items(("#", ":"))
        case "de":
            items = get_items(("#", ":"))
        case "el":
            items = get_items((": ", "#"))
        case "en":
            items = []
            for item in get_items(("",), skip=("===etymology", "{{pie root")):
                if "{{zh-x" in item or "{{zh-q" in item:
                    item = item.replace("collapsed=y", "collapsed=n")
                    item = utils.clean(context.expand(item, "en"))
                items.append(item)
        case "eo":
            items = get_items((":", "#"))
        case "es":
            items = get_items(("#",), skip=("=== etimología",))
        case "eu":
            items = [
                line.lstrip(":#* ")
                for line in parsed_section.contents.splitlines()
                if not line.startswith(("{{", "}}", "|"))
            ]
        case "fi":
            items = get_items(("#", r"\*"))
        case "fr":
            definitions: list[Definition] = []
            tables = parsed_section.tables
            tableindex = 0
            ignored_terms = get_ignored_terms(lang_src, lang_dst)
            for section in parsed_section.get_lists():
                for idx, section_item in enumerate(section.items):
                    if any(ignore_me in section_item.lower() for ignore_me in ignored_terms):
                        continue
                    if section_item == ' {| class="wikitable"':
                        phrase = utils.table2html(word, lang_dst, tables[tableindex])
                        definitions.append(phrase)
                        tableindex += 1
                    else:
                        if defi := utils.process_templates(
                            word, section_item, lang_dst, templates_status=templates_status
                        ):
                            definitions.append(defi)

                        subdefinitions: list[SubDefinition] = []
                        for sublist in section.sublists(i=idx):
                            subdefinitions.extend(
                                subdefi
                                for subcode in sublist.items
                                if (
                                    subdefi := utils.process_templates(
                                        word, subcode, lang_dst, templates_status=templates_status
                                    )
                                )
                            )
                        if subdefinitions:
                            definitions.append(subdefinitions)
            return definitions
        case "hu":
            items = get_items(("#", r"\*")) or [parsed_section.contents]
        case "it":
            items = get_items(("",), skip=("=== {{etim",))
        case "ja":
            items = get_items(("#", r"\*"))
        case "jbo":
            items = get_items(("",), skip=("===vlakra", "=== vlakra"))
        case "la":
            items = [line for line in parsed_section.contents.splitlines() if not line.startswith((":", "*"))]
        case "mg":
            items = [line.lstrip("#:") for line in parsed_section.contents.splitlines()]
        case "nl":
            items = get_items((r"\*",))
        case "no":
            items = get_items(("#", ":", r"\*"))
        case "pl":
            items = get_items((r":[ ]*\(\d+\.\d+\)", r":[ ]*\(\d+\.\d+-\d+\)", ":"))
        case "pt":
            items = get_items(("#", r"[:]", r"\*"))
        case "ro":
            items = get_items(("#", r"\*"))
        case "sv":
            # Remove the leading template name, and trailing `}}`
            items = [
                tpl.__str__()[len("{{etymologi|") : -2] for tpl in parsed_section.templates if tpl.name == "etymologi"
            ]
        case "th":
            items = [line.lstrip("#") for line in parsed_section.contents.splitlines() if not line.startswith("#:")]
        case "tr":
            items = get_items(("#", ":"))
        case "uk":
            items = [line.lstrip(":;#*") for line in parsed_section.contents.splitlines()]
        case "zh":
            items = []
            for line_ in parsed_section.contents.splitlines():
                line = line_.lstrip(":;#*")
                if "{{zh-x" in line or "{{zh-q" in line:
                    item = line.replace("collapsed=y", "collapsed=n")
                    item = utils.clean(context.expand(item, "zh"))
                items.append(line)
        case _:
            items = [parsed_section.contents]

    ignored_terms = {term.lower() for term in lang.definitions_to_ignore[lang_dst]}
    etyms = [
        etyl.replace("<br/>", "") if lang_src == "jbo" else etyl.lstrip(": ")
        for item in items
        if item
        and all(ignore_me not in item.lower() for ignore_me in ignored_terms)
        and (etyl := utils.process_templates(word, item, lang_dst, templates_status=templates_status))
        and len(etyl) > 1
    ]

    return clean_etymologies(etyms, word, lang_src)  # type: ignore[return-value]


def _find_pronunciations(top_sections: list[wtp.Section], lang_src: str, lang_dst: str, word: str) -> list[str]:
    """Find pronunciations."""
    results = []
    func = lang.find_pronunciations[lang_src]

    args = [lang_dst]
    if lang_src in {"ko", "la", "ru", "uk"}:
        args.append(word)

    for top_section in top_sections:
        if result := func(top_section.contents, *args):
            results.extend(result)

    return utils.unique(results)


def section_title(section: wtp.Section) -> str:
    title = section.title
    return title.replace(" ", "").lower().strip() if title else ""


def find_all_sections(
    code: str, lang_src: str, lang_dst: str
) -> tuple[list[wtp.Section], list[tuple[str, str, wtp.Section]]]:
    """Find all sections holding definitions."""
    parsed = wtp.parse(code)
    all_sections: list[tuple[str, str, wtp.Section]] = []
    level = lang.section_level[lang_dst]
    head_sections = tuple(hs.replace(" ", "") for hs in lang.head_sections[lang_dst])

    # Add fake section for etymology if in the leading part
    if lang_src == "ca":
        etyl_l_sections = lang.etyl_section[lang_dst]
        for leading_part in get_sections(parsed, include_subsections=False, level=level):
            if section_title(leading_part) not in head_sections:
                continue

            all_sections.extend(
                (
                    section_title(leading_part),
                    etyl_l_sections[0],
                    wtp.Section(f"=== {etyl_l_sections[0]} ===\n{line}"),
                )
                for line in leading_part.contents.split("\n")
                if line.startswith(etyl_l_sections)
            )

    # Get interesting top sections
    # [EN] Prevent selecting "Malayalam" when looking for "Malay" sections
    if lang_src == "en":
        top_sections = [
            section for section in get_sections(parsed, level=level) if section_title(section) in head_sections
        ]
    else:
        top_sections = [
            section for section in get_sections(parsed, level=level) if section_title(section).startswith(head_sections)
        ]
    # We want the translingual section to come last
    if len(top_sections) > 1 and section_title(top_sections[0]) in POS_TRANSLINGUAL:
        top_sections.reverse()

    # Get all sections without any filtering
    all_sections.extend(
        (section_title(top_section), str(section.title).strip(), section)
        for top_section in top_sections
        for sublevel in lang.section_sublevels[lang_dst]
        for section in get_sections(top_section, include_subsections=False, level=sublevel)
    )

    return top_sections, all_sections


def fmt_internation_pos(locale: str) -> str:
    parens = "(", ")"
    sep = " "
    match locale:
        case "ja" | "zh":
            parens = "（", "）"
            sep = ""
        case "ko":
            sep = ""
    return f"{sep}{parens[0]}{INTERNATIONAL_POS[locale]}{parens[1]}"


def prettify_pos(top_title: str, section: wtp.Section, lang_src: str, lang_dst: str) -> str:
    section_pos = str(section.title).strip().lower()

    if lang_src == "en" and section_pos.startswith("etymology"):
        # Most of the time, definitions are symbols outside a subsection, like in the "wa" word
        section_pos = "symbol"
    elif lang_src == "es" and section_pos.startswith("etimología"):
        # Well, lets just put those elsewhere
        section_pos = "sustantivo"
    elif lang_src == "lt":
        section_pos = section_pos.strip("'")
    elif lang_src == "pt" and "etimologia" in section_pos:
        # Well, lets just put those elsewhere
        section_pos = "substantivo"

    pretty_pos = utils.format_pos(lang_src, section_pos)

    if pretty_pos != "Trans" and top_title in POS_TRANSLINGUAL:
        pretty_pos += fmt_internation_pos(lang_src)

    # A potential gender, specified in the section content, is merged into the current POS ("Noun" becomes "Noun f.")
    if pretty_pos != "Trans" and (genders := lang.find_genders[lang_src](section.contents, lang_dst)):
        pretty_pos += f"|{fmt_genders(genders)}"

    return pretty_pos


RE_DE_FIND_POS = re.compile(r"\{\{\w++\|([^|}]++)")


def find_sections(word: str, code: str, lang_src: str, lang_dst: str) -> tuple[list[wtp.Section], Sections]:
    """Find the correct section(s) holding the current locale definition(s)."""
    ret = defaultdict(list)
    wanted = lang.sections[lang_dst]
    etyl_section = lang.etyl_section[lang_dst]
    top_sections, all_sections = find_all_sections(code, lang_src, lang_dst)
    current_genders: list[str] = []
    homonyms_genders: list[tuple[tuple[int, int], list[str]]] = []
    current_pos = ""

    if lang_src == "de":
        # DE sets the part of speech, and the eventual gender, in the parent section: `=== {{Wortart|Substantiv|Deutsch}}, {{n}} ===`
        all_sections.sort(key=lambda item: item[2].span[0])
    elif lang_src in {"bg", "ru", "uk"}:
        # Genders are found in inflections
        current_genders = lang.find_genders[lang_src](top_sections[0].contents, lang_src)
        # Homonyms have their own: "стать" is a verb, then a feminine noun
        homonyms_genders = [
            (homonym.span, lang.find_genders[lang_src](homonym.contents, lang_src))
            for top_section in top_sections
            for homonym in get_sections(top_section, level=lang.section_level[lang_dst] + 1)
        ]

    for top_title, title, section in all_sections:
        title = title.lower()
        if lang_src == "lt":
            title = title.strip("'")

        if lang_src == "de" and section.level == 3:
            if new_pos := "/".join(RE_DE_FIND_POS.findall(title)):
                current_pos = new_pos
                current_genders = lang.find_genders[lang_src](title, lang_src)
            continue

        # Filter on interesting sections
        if title.startswith(wanted):
            if lang_src == "de":
                if title in etyl_section:
                    pos = title
                else:
                    current_pos = current_pos or title
                    if "synonyme" in title:
                        current_pos = "synonyme"
                    pos = utils.format_pos("de", current_pos)
                    if pos != "Trans" and current_genders:
                        pos += f"|{fmt_genders(current_genders)}"
            elif title in etyl_section:
                pos = title
            else:
                pos = prettify_pos(top_title, section, lang_src, lang_dst)
                if lang_src in {"bg", "ru", "uk"}:
                    genders = next(
                        (genders for (start, end), genders in homonyms_genders if start <= section.span[0] < end),
                        current_genders,
                    )
                    if pos != "Trans" and genders and "|" not in pos:
                        pos += f"|{fmt_genders(genders)}"
                elif lang_src == "es" and pos != "Trans":
                    genders_: list[str] = []
                    if "ambiguo" in title:
                        genders_.append("amb")
                    if "femenino" in title:
                        genders_.append("f")
                    if "masculino" in title:
                        genders_.append("m")
                    if genders_:
                        pos += f"|{fmt_genders(genders_)}"
            ret[pos].append(section)
        elif DEBUG_SECTIONS == "1":
            print(f"Title section rejected: {title!r} {word=}", flush=True)
        elif DEBUG_SECTIONS == title:
            assert 0  # Break the rendering to report the word as an error and be able to look into it

    return top_sections, ret


RE_VARIANT = re.compile(r"\b\(I*+\)\b")


def add_potential_variant(
    word: str,
    tpl: str,
    locale: str,
    variants: list[str],
    *,
    repl: Callable[[str, str], str] = re.compile(r"(</?[^>]++>)").sub,
    is_reverse_variant: bool = False,
) -> None:
    """
    >>> _ = context.reset("fr")
    >>> context.new_word("word")

    Ensure a variant identical to the word is not taken into account:
    >>> variants_lst = []
    >>> add_potential_variant("19e", "{{flexion|19{{e}}}}", "fr", variants_lst)
    >>> variants_lst
    []

    Ensure HTML tags are stripped from variants:
    >>> variants_lst = []
    >>> add_potential_variant("19es", "{{flexion|19{{e}}}}", "fr", variants_lst)
    >>> variants_lst
    ['19e']

    Ensure false positives are taken into account:
    >> variants_lst = []
    >> add_potential_variant("401(k)s", "{{flexion|401(k)s}}", "fr", variants_lst)
    >> variants_lst
    ['401(k)']

    Ensure variants with special templates are properly taken into account:
    >>> variants_lst = []
    >>> add_potential_variant("Ires", "{{flexion|Ier{{!}}I{{er}}}}", "fr", variants_lst)
    >>> variants_lst
    ['Ier']

    [NL] We do allow some special parenthesis
    >>> variants_lst = []
    >>> add_potential_variant("ijzerIIIfosfaten", "{{noun-pl|ijzer(III)fosfaat}}", "nl", variants_lst)
    >>> variants_lst
    ['ijzer(III)fosfaat']
    """
    if (variant := utils.process_templates(word, tpl, locale, variant_only=True)) and (
        variant_cleaned := repl("", variant)
    ) != word:
        # Example of false positive we try to prevent in the condition:
        #    [DE] word="Halles (Saale)" variant="Halle (Saale)"
        #    [EN] word="401(k)s"        variant="401(k)"
        if (
            any(char in variant_cleaned for char in "<>|={}")
            or any(char in variant_cleaned for char in "()")
            and all(char not in word for char in "()")
            and not (locale == "nl" and RE_VARIANT.search(variant_cleaned))
        ):
            kind = "variant"
            if is_reverse_variant:
                kind = f"reverse {kind}"
            log.warning("Potential %s issue: %r → %r for word=%r", kind, variant, variant_cleaned, word)
            return
        variants.append(variant_cleaned)


def adjust_wikicode(
    code: str,
    locale: str,
    *,
    templates_status: list[tuple[str, str]] | None = None,
    word: str = "",
) -> str:
    # Keep interesting sections only
    if not (code := utils.extract_relevant_sections(code, locale)):
        return ""

    code = context.clean_html_input(code, locale)
    return lang.adjust_wikicode[locale](code, locale, templates_status=templates_status, word=word)  # type: ignore[no-any-return]


def parse_word(
    word: str,
    code: str,
    locale: str,
    *,
    force: bool = False,
    templates_status: list[tuple[str, str]] | None = None,
) -> Word | None:
    """Parse *code* Wikicode to find word details.
    *force* can be set to True to force the pronunciation guessing.
    It is disabled by default to speed-up the overall process, but enabled when
    called from `get_word.get_and_parse_word()`.
    """
    # Init the Lua interpreter for this word
    if DEBUG_LUA:
        log.info(word)
    context.new_word(word)

    lang_src, lang_dst = utils.guess_locales(locale, use_log=False)

    # Fast path: stop right now when nothing interesting is found for this word
    if not (code := adjust_wikicode(code, lang_dst, templates_status=templates_status, word=word)):
        return None

    top_sections, parsed_sections = find_sections(word, code, lang_src, lang_dst)
    prons = []
    etymology = []
    etymology_sections: list[wtp.Section] = []
    definitions: Definitions = OrderedDict()
    variants: list[str] = []
    reverse_variants: list[str] = []

    # Etymology (pre-select sections)
    if lang_src != "sv" and parsed_sections:
        for section in lang.etyl_section[lang_dst]:
            etymology_sections.extend(
                wtp.Section(etyl_data.__str__()) for etyl_data in parsed_sections.pop(section, [])
            )

    # Definitions
    if parsed_sections:
        definitions = find_definitions(word, parsed_sections, lang_src, lang_dst, templates_status=templates_status)

    # Variants
    if parsed_sections:
        interesting_templates = lang.variant_templates[lang_dst]
        interesting_templates_reverse = lang.reverse_variant_templates[lang_dst]
        for parsed_section in parsed_sections.values():
            for parsed in parsed_section:
                parsed_title = (parsed.title or "").strip()
                for tpl in parsed.templates:
                    tpl = str(tpl)
                    if lang_src == "es" and tpl in parsed_title:
                        # [ES] `=== {{verbo transitivo|en}} ===` section title seen as a variant template
                        continue
                    if tpl.startswith(interesting_templates):
                        add_potential_variant(word, tpl, lang_dst, variants)
                    elif tpl.startswith(interesting_templates_reverse):
                        add_potential_variant(word, tpl, lang_dst, reverse_variants, is_reverse_variant=True)
        if variants:
            variants = sorted(set(variants))
        if reverse_variants:
            reverse_variants = sorted(set(reverse_variants))

    # Some words have no head sections but only a list of definitions at the root of the "top" section.
    # Sometimes, there will be a section for synonyms, and we still need to check for top-section-less data.
    if (lang_src == "no" and (not definitions or (len(definitions) == 1 and "Synonymer" in definitions))) or (
        lang_src == "pt"
        and (not variants and not reverse_variants)
        and (
            not definitions
            or (
                len(definitions) == 1
                and any(syn in definitions for syn in ("Sinónimo", "Sinónimos", "Sinônimo", "Sinônimos"))
            )
        )
    ):
        top_section = top_sections[0]
        top_section.title = "top"
        section_pos = prettify_pos(section_title(top_section), top_section, lang_src, lang_dst)
        definitions |= find_definitions(
            word, {section_pos: top_sections}, lang_src, lang_dst, templates_status=templates_status
        )

    # Selecting an abbreviation in a book often leaves its final dot out, so "тыс" should find "тыс."
    if definitions and word.endswith(".") and any(char.isalpha() for char in word):
        reverse_variants = sorted({*reverse_variants, word.rstrip(".")})

    # [RU] Books are mostly printed without "ё", so "елка" should find "ёлка", and "черного" should find "чёрный"
    if lang_src == "ru" and (definitions or reverse_variants):
        without_yo = {form.replace("ё", "е").replace("Ё", "Е") for form in (word, *reverse_variants)}
        reverse_variants = sorted({*reverse_variants, *without_yo} - {word})

    if definitions or force:
        for pron in (prons := _find_pronunciations(top_sections, lang_src, lang_dst, word)).copy():
            if "{{" in pron:
                log.warning("Malformed pronunciation in %r: %r", word, pron)
                prons.remove(pron)
        definitions.pop("Trans", None)

    # Etymology
    if definitions:
        if lang_src == "sv":
            for top in top_sections:
                etymology.extend(find_etymology(word, lang_src, lang_dst, top, templates_status=templates_status))
        elif etymology_sections:
            for section in etymology_sections:
                etymology.extend(find_etymology(word, lang_src, lang_dst, section, templates_status=templates_status))

        if etymology:
            # Remove duplicates
            seen = set()
            etymology = [e for e in etymology if isinstance(e, list) or not (e in seen or seen.add(e))]  # type: ignore[func-returns-value]

    return Word(prons, etymology, definitions, variants, reverse_variants)


def render_word(
    w: tuple[str, str],
    results: Words,
    locale: str,
    *,
    templates_status: list[tuple[str, str]] | None = None,
) -> None:
    word, code = w
    try:
        details = parse_word(word, code, locale, templates_status=templates_status)
    except Exception:
        log.exception("ERROR with %r", word)
    else:
        if details and (details.definitions or details.variants or details.reverse_variants):
            results[word] = details
        elif DEBUG_EMPTY_WORDS:
            print(f"Empty {word = }", flush=True)

    if DEBUG_LUA:
        log.info("Job done.")


def render_word_job(
    w: tuple[str, str], locale: str
) -> tuple[str, Word | None, list[tuple[str, str]], context.TemplatesPerf]:
    """Render a word in a worker, and send the result back to the parent process.

    Returning the result is much cheaper than writing it into a `multiprocessing.Manager()` proxy,
    as every proxy access is a round-trip to the single manager process.
    """
    results: Words = {}
    templates_status: list[tuple[str, str]] = []
    render_word(w, results, locale, templates_status=templates_status)
    return w[0], results.get(w[0]), templates_status, context.pop_templates_perf()


def add_redirection(words: Words, word: str, redirect_to: str, lang_src: str) -> bool:
    """
    Make a redirection page a variant of the word it redirects to. Return False when that word is unknown.

    >>> words = {"защёлкнутый": Word()}
    >>> add_redirection(words, "защёлкнутое", "защёлкнутый", "ru")
    True
    >>> add_redirection(words, "защёлкнутым", "неизвестный", "ru")
    False

    [RU] As in `parse_word()`, the spelling without "ё" is added too ("защелкнутое" should find "защёлкнутый"):
    the forms of participles are redirection pages.
    >>> words["защёлкнутый"].reverse_variants
    ['защёлкнутое', 'защелкнутое']
    """
    if (details := words.get(redirect_to)) is None:
        return False
    details.reverse_variants.append(word)
    if lang_src == "ru" and (without_yo := word.replace("ё", "е").replace("Ё", "Е")) != word:
        details.reverse_variants.append(without_yo)
    return True


def init_worker(locale: str) -> None:
    utils.setup_logging(*utils.guess_locales(locale, use_log=False))
    if not context.setup_modules_db(locale):
        sys.exit(1)


def render(
    in_words: list[tuple[str, str]],
    redirections: list[tuple[str, str]],
    locale: str,
    workers: int,
    *,
    parallelism_start_method: str = "spawn",
) -> Words:
    if parallelism_start_method == "fork":
        warnings.filterwarnings("ignore", category=DeprecationWarning, message=".*may lead to deadlocks in the child.*")

    if multiprocessing.get_start_method() != parallelism_start_method:
        multiprocessing.set_start_method(parallelism_start_method, force=True)

    results_final: Words = {}
    templates_status: list[tuple[str, str]] = []

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold blue]{task.description}"),
        BarColumn(complete_style="green", finished_style="bold green"),
        TaskProgressColumn(),
        MofNCompleteColumn(),
        TextColumn("•"),
        TimeElapsedColumn(),
        transient=False,
    ) as progress:
        lang_src, lang_dst = utils.guess_locales(locale, use_log=False)
        main_task = progress.add_task(
            f"[cyan][{lang_src.upper()}-{lang_dst.upper()}] Rendering words",
            total=len(in_words),
        )
        with multiprocessing.Pool(processes=workers, initializer=init_worker, initargs=(locale,)) as pool:
            for word, details, word_templates_status, templates_perf in pool.imap_unordered(
                partial(render_word_job, locale=locale),
                in_words,
                chunksize=constants.WORKER_CHUNK_SIZE,
            ):
                if details is not None:
                    results_final[word] = details
                templates_status.extend(word_templates_status)
                if templates_perf:
                    context.merge_templates_perf(templates_perf)
                progress.advance(main_task)

        # Final update to ensure we show 100%
        progress.update(
            main_task,
            completed=len(in_words),
            description=f"[magenta][{lang_src.upper()}-{lang_dst.upper()}] Rendered words [green]✓[/green]",
        )

        # Reset the file logger (workaround for logs being erased at this point for whatever reason)
        utils.setup_logging(lang_src, lang_dst)

        utils.check_for_templates_status(templates_status)

        # Reverse variants are handled as rendered, before redirections are added to `reverse_variants`
        rendered_reverse_variants = [
            (word, details.reverse_variants.copy())
            for word, details in results_final.items()
            if details.reverse_variants
        ]
        rendered_count = len(results_final)

        redirection_task = progress.add_task(
            f"[magenta][{lang_src.upper()}-{lang_dst.upper()}] Adding redirections",
            total=len(redirections),
        )
        redirection_count = 0
        for word, redirect_to in redirections:
            if add_redirection(results_final, word, redirect_to, lang_src):
                redirection_count += 1
                progress.update(redirection_task, completed=redirection_count)
        progress.update(
            redirection_task,
            total=redirection_count,
            description=f"[magenta][{lang_src.upper()}-{lang_dst.upper()}] Added redirections [green]✓[/green]",
        )

        if lang.reverse_variant_templates[lang_dst]:
            reverse_task = progress.add_task(
                f"[magenta][{lang_src.upper()}-{lang_dst.upper()}] Handling reverse variants",
                total=rendered_count,
            )
            # Words without reverse variants need no work
            progress.advance(reverse_task, rendered_count - len(rendered_reverse_variants))

            for word, reverse_variants in rendered_reverse_variants:
                for form in reverse_variants:
                    if form.startswith("trad:"):
                        continue
                    try:
                        results_final[form].variants = sorted({*results_final[form].variants, word})
                    except KeyError:
                        results_final[form] = Word(variants=[word])
                progress.advance(reverse_task)

            progress.update(
                reverse_task,
                description=f"[magenta][{lang_src.upper()}-{lang_dst.upper()}] Handled reverse variants [green]✓[/green]",
            )

        results_final = hook_after(results_final, progress)

    return results_final


_encoder = msgspec.json.Encoder()


def _word_to_payload(entry: Word) -> dict[str, object]:
    payload: dict[str, object] = {}
    if entry.definitions:
        if entry.pronunciations:
            payload["pronunciations"] = entry.pronunciations
        if entry.etymology:
            payload["etymology"] = entry.etymology
        payload["definitions"] = entry.definitions
    if entry.variants:
        payload["variants"] = entry.variants
    if entry.reverse_variants:
        payload["reverse_variants"] = entry.reverse_variants
    return payload


def save(output: Path, words: Words) -> None:
    """Persist data as a JSON object with one entry per line."""
    if not words:
        log.warning("No words to save.")
        return

    output.parent.mkdir(exist_ok=True, parents=True)
    encode = _encoder.encode
    start = monotonic()

    with output.open("wb") as fh:
        fh.write(b"{\n")
        items = iter(words.items())
        first_word, first_entry = next(items)
        fh.write(encode(first_word))
        fh.write(b":")
        fh.write(encode(_word_to_payload(first_entry)))

        for word, entry in items:
            fh.write(b",\n")
            fh.write(encode(word))
            fh.write(b":")
            fh.write(encode(_word_to_payload(entry)))

        fh.write(b"\n}\n")

    log.info("Saved %s words into %s in %s", f"{len(words):,}", output, timedelta(seconds=monotonic() - start))


def get_source_dir(lang_src: str, lang_dst: str) -> Path:
    return Path(os.getenv("CWD", "")) / "data" / lang_dst / lang_src


def get_output_file(source_dir: Path, snapshot: str) -> Path:
    return source_dir / f"data-{snapshot}.json"


def load_words(lang_src: str, lang_dst: str) -> tuple[str, list[tuple[str, str]], list[tuple[str, str]]]:
    if lang_src == "de":
        # It is not possible to use a regexp matcher
        def has_interesting_sections(wikicode: str) -> bool:
            wikicode = wikicode.lower()
            return any(hs in wikicode for hs in lang.head_sections[lang_dst])
    elif lang_src == "la":
        has_interesting_sections = re.compile(
            rf"(?im)^={{{lang.section_level[lang_dst]}}}[ ]*+(?:{'|'.join(re.escape(hs) for hs in lang.head_sections[lang_dst])})"
        ).search  # type: ignore[assignment]
    else:
        has_interesting_sections = re.compile(
            rf"(?im)^={{{lang.section_level[lang_dst]}}}[ ]*+(?:{'|'.join(re.escape(hs) for hs in lang.head_sections[lang_dst])})[ ]*+="
        ).search  # type: ignore[assignment]

    ctx = context.get_ctx()

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold blue]{task.description}"),
        BarColumn(complete_style="green", finished_style="bold green"),
        TimeElapsedColumn(),
    ) as progress:
        task = progress.add_task(f"[cyan][{lang_src.upper()}-{lang_dst.upper()}] Loading words", total=None)
        words = [item for item in ctx.fetch_words() if has_interesting_sections(item[1])]

        # Final update to ensure we show 100%
        progress.update(
            task,
            total=100,
            completed=100,
            description=f"[magenta][{lang_src.upper()}-{lang_dst.upper()}] Loaded words [green]✓[/green]",
        )

    redirections = list(ctx.fetch_redirections())
    snapshot = ctx.snapshot
    context.close_ctx()
    return snapshot, words, redirections


def hook_after(words: Words, progress: Progress) -> Words:
    return words


def main(locale: str, *, workers: int = multiprocessing.cpu_count(), parallelism_start_method: str = "spawn") -> int:
    """Entry point."""

    start = monotonic()

    if not context.setup_modules_db(locale):
        log.error("No dump found. Run with --parse first ... ")
        return 1

    lang_src, lang_dst = utils.guess_locales(locale)
    snapshot, in_words, redirections = load_words(lang_src, lang_dst)
    if not in_words:
        log.error("No word found!")
        return 1

    log.info("Rendering ...")
    workers = workers or multiprocessing.cpu_count()
    words = render(
        in_words,
        redirections,
        locale,
        workers,
        parallelism_start_method=parallelism_start_method,
    )

    ret = 1
    if words:
        source_dir = get_source_dir(lang_src, lang_dst)
        output = get_output_file(source_dir, snapshot)
        save(output, words)
        ret = 0

    log.info("Render done in %s!", timedelta(seconds=monotonic() - start))
    return ret
