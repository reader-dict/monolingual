import re
from collections import defaultdict
from collections.abc import Iterator
from logging import getLogger

from ... import context, utils

log = getLogger(__name__)

# The tables, as a wikitable (`{| … |}`) or as HTML (`<table> … </table>`)
RE_TABLES = re.compile(r"(?ms)<table\b.*?</table>|^\{\|.*?^\|\}")
RE_LINK = re.compile(r"\[\[([^\[\]]++)\]\]")
# What separates the cells of a line, whatever the markup: HTML tags, and the `|` of the wikitables.
# The separators are kept, to know when an HTML header starts and ends.
RE_SPLIT_CELLS = re.compile(r"(<[^<>]*+>|\|)")
RE_TAG_NAME = re.compile(r"<(/?[a-zA-Z]++)")
RE_PLACEHOLDER = re.compile(r"\x00(\d++)\x00(?:\s*+\([^()]*+\))?")
# `<strong class="error">Template loop detected: [[:Template:SAYFAADI]]</strong>es` → `[[WORDes]]`
RE_LOOP = re.compile(
    r"""(?:<strong class="error">)?Template loop detected: \[\[[^\[\]]*+\]\](?:</strong>)?([^<>|\n]*+)"""
)


def link_to_forms(link: str) -> list[str]:
    """
    >>> link_to_forms("giydim")
    ['giydim']
    >>> link_to_forms("föo|foo")
    ['föo', 'foo']
    >>> link_to_forms("foö#Türkçe|foo")
    ['foo']
    >>> link_to_forms("foö#Türkçe")
    []
    """
    if "#" in link:
        return [utils.cleanup_rev_variant(link.split("|", 1)[1])] if "|" in link else []
    return [utils.cleanup_rev_variant(part) for part in link.split("|")]


def data_cells(table: str) -> Iterator[str]:
    """
    Yield the content of the data cells of a table, whatever its markup.
    The headers (`<th>` cells, and wikitable lines starting with `!`) and the wikitable markup are skipped.
    The cell attributes are yielded too: they are never a link.

    >>> list(data_cells('<table><tr><th>Yalın</th><td style="x">a</td><td>b<br>c</td></tr></table>'))
    ['a', 'b', 'c']
    >>> list(data_cells('{| class="x"\\n|+ Başlık\\n|-\\n! style="x" | Yalın\\n| style="x" | a || b\\n|}'))
    ['style="x"', 'a', 'b']
    """
    in_html_header = False
    for line in table.splitlines():
        if line.lstrip().startswith(("{|", "|-", "|}", "|+", "!")):
            continue
        for part in RE_SPLIT_CELLS.split(line):
            if tag := RE_TAG_NAME.match(part):
                if (name := tag[1].lower()) == "th":
                    in_html_header = True
                elif name in {"/th", "td"}:
                    in_html_header = False
            elif part != "|" and (cell := part.strip()) and not in_html_header:
                yield cell


def table_to_forms(word: str, wikitext: str) -> list[str]:
    """
    Find the forms in the inflection tables: the links alone in their cell.

    The layout of the tables changes often, so this does not depend on it: wikitable or HTML, styles, headers.
    The links in a text (like notes and explanations) are not forms.

    >>> table_to_forms("giymek", '<table><tr><th>1. kişi<br />ben / biz</th><td style="x">[[giydim]]</td><td>[[giydik]]<br>[[giydiğimiz]]</td></tr></table>\\n[[ek|Eklerin]] gösteriminde, [[yardımcı ünsüz]]dür.')
    ['giydik', 'giydim', 'giydiğimiz']
    >>> table_to_forms("sarman", '{| class="wikitable"\\n|-\\n! Yalın\\n| sarman\\n| [[sarmanlar]]\\n|-\\n! Belirtme\\n| style="x" | [[sarmanı]] || [[sarmanları]]\\n|}')
    ['sarmanlar', 'sarmanları', 'sarmanı']
    >>> table_to_forms("ad", '{|\\n| <strong class="error">Template loop detected: [[:Template:SAYFAADI]]</strong>lar\\n|}')
    ['adlar']
    >>> table_to_forms("υποατομικός", "{| style='background:#fdfdfd; text-align:center; width:100%' class='çekim inflection-table'\\n| style='color:black' | [[υποατομικός#Yunanca|υποατομικός]] (ypoatomikós)\\n| style='color:black' | [[υποατομική#Yunanca|υποατομική]] (ypoatomikí)\\n|}")
    ['υποατομική']
    >>> table_to_forms("hamsi", "hamsi (''belirtme hâli'' <b>[[hamsiyi#Türkçe|hamsiyi]]</b>)")
    []
    """
    forms: set[str] = set()

    for table in RE_TABLES.findall(wikitext):
        if "Template loop detected" in table:
            table = RE_LOOP.sub(rf"[[{word}\1]]", table)

        # Replace the links by placeholders, so that their `|` is not taken for a cell separator
        parts = RE_LINK.split(table)
        links = parts[1::2]
        protected = "".join(part if idx % 2 == 0 else f"\x00{idx // 2}\x00" for idx, part in enumerate(parts))

        for cell in data_cells(protected):
            if placeholder := RE_PLACEHOLDER.fullmatch(cell):
                forms.update(link_to_forms(links[int(placeholder[1])]))

    forms.discard(word)
    forms.discard("")

    return sorted(forms)


RE_VARIANT = re.compile(r"<i>\[\[[^|]++\|([^\]]++)\]\]</i>")


def render_variant(tpl: str, parts: list[str], data: defaultdict[str, str], word: str) -> str:
    """
    >>> render_variant("flexion", ["bulmaca"], defaultdict(str), "bulmacamda")
    'bulmaca'

    >>> render_variant("çekim", ["payandalamak", "", "2t", "imp", "neg"], defaultdict(str, {"dil": "tr"}), "payandalama")
    'payandalamak'

    >>> render_variant("hâl", ["Avusturyalılık", "ğın"], defaultdict(str), "Avusturyalılık'ın")
    'Avusturyalılık'
    >>> render_variant("hâl", [], defaultdict(str), "Avusturyalılık'ın")
    'Avusturyalılık'

    >>> render_variant("mastarı", ["payandalamak"], defaultdict(str, {"dil": "tr"}), "payandalama")
    'payandalamak'

    >>> _ = context.reset("tr")

    >>> context.new_word("yüz")
    >>> render_variant("fiil", ["yüz", ""], defaultdict(str), "yüz")
    'yüzmek'
    """
    if tpl == "flexion":
        return parts[0].strip()

    if tpl != "fiil":
        return parts[0] if parts else word.split("'", 1)[0]

    expanded = context.expand(utils.reconstruct_tpl(tpl, parts, data), "tr")
    if base := RE_VARIANT.search(expanded):
        return base[1]
    return ""


def render_reverse_variant(tpl: str, parts: list[str], data: defaultdict[str, str], word: str) -> str:
    """
    >>> render_reverse_variant("rev-flexion", ["iğne yapraklarda"], defaultdict(str), "iğne yaprak")
    'iğne yapraklarda'
    """
    if tpl == "rev-flexion":
        return parts[0].strip()

    table = context.expand(utils.reconstruct_tpl(tpl, parts, data), "tr")
    forms = table_to_forms(word, table)
    if not forms and RE_TABLES.search(table):
        log.warning("No forms found in the {{%s}} table of %r: did its layout change?", tpl, word)
    return "|".join(forms)


handlers = {
    **dict.fromkeys(
        {
            "ad-hâl",
            "çekim",
            "fiil",
            "flexion",
            "hâl",
            "mastarı",
        },
        render_variant,
    ),
    "rev-flexion": render_reverse_variant,
    # This is not useful to keep that data since it changes the previous words only, not the current one
    # Ex: https://tr.wiktionary.org/wiki/ketum
    "çekim-sıfat": lambda *_: "",
}


def append_to_reverse_variants(tpl: str) -> None:
    """Dynamically append a template to reverse variants templates."""
    if tpl in handlers:
        return
    handlers[tpl] = render_reverse_variant
