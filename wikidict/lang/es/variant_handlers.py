import re
from collections import defaultdict

from ... import context, utils


def cleanup(form: str) -> str:
    return utils.cleanup_rev_variant(form, rpl=["haber ", "(о) "])


RE_FIND_FORMS1 = re.compile(r"\[\[([^#|]++)")
RE_FIND_FORMS2 = re.compile(r"(?m)^\|[ ]*+([^|=\n]++)$")


def table_to_forms(word: str, wikitext: str) -> list[str]:
    lines = "\n".join(
        [line for line in wikitext.splitlines() if line.startswith("|") and not line.startswith(("|-", "|}"))]
    )

    forms = {cleanup(form) for form in RE_FIND_FORMS1.findall(lines) or RE_FIND_FORMS2.findall(lines)}
    forms.discard(word)
    forms.discard("―")
    forms.discard("-")
    forms.discard("")

    return sorted(forms)


def render_variant(tpl: str, parts: list[str], data: defaultdict[str, str], word: str) -> str:
    """
    >>> render_variant("forma participio", ["apropiado", "femenino"], defaultdict(str), "")
    'apropiado'
    >>> render_variant("forma participio", ["gastado", "femenino"], defaultdict(str, {"v": "gastar"}), "")
    'gastar'
    """
    return data["v"] or parts[0]


RE_CLEANUPS = [
    (re.compile(r"<sup>[^<]+</sup>"), ""),
    # Prevent keeping the "haber" auxiliary
    # `[[habrías|habrías]][[ superscripto| superscripto]]` → `[[superscripto|superscripto]]`
    (re.compile(r"\[\[(h[^|]++)\|\1\]\]\[\[ ([^|]++)\| \2\]\]"), r"[[\2|\2]]"),
]


def render_reverse_variant(tpl: str, parts: list[str], data: defaultdict[str, str], word: str) -> str:
    """
    >>> render_reverse_variant("rev-flexion", ["foo"], defaultdict(str), "")
    'foo'
    >>> render_reverse_variant("es.pron", [], defaultdict(str), "ellos")
    ''
    """
    if tpl == "rev-flexion":
        return parts[0]

    # The table of all personal pronouns: they are not forms of each other
    if tpl == "es.pron":
        return ""

    table = context.expand(utils.reconstruct_tpl(tpl, parts, data), "es")
    if not table.startswith("{|"):
        if (idx := table.find("{|")) == -1:
            return ""
        table = table[idx:]

        for pattern, rpl in RE_CLEANUPS:
            table = pattern.sub(rpl, table)

    return "|".join(table_to_forms(word, table))


handlers = {
    **dict.fromkeys(
        {
            "enclítico",
            "f.adj2",
            "f.s.p",
            "forma adjetiva",
            "forma adjetivo",
            "forma adjetivo 2",
            "forma artículo",
            "forma diminutivo",
            "forma participio",
            "forma pronombre",
            "forma sufijo",
            "forma sustantivo",
            "forma sustantivo plural",
            "forma verbo",
            "f.v",
            "gerundio",
            "grafía",
            "grafía anticuada",
            "grafía informal",
            "grafía obsoleta",
            "grafía rara",
            "grafía subestándar",
            "infinitivo",
            "participio",
        },
        render_variant,
    ),
    "rev-flexion": render_reverse_variant,
}


def append_to_reverse_variants(tpl: str) -> None:
    """Dynamically append a template to reverse variants templates."""
    if tpl in handlers:
        return
    handlers[tpl] = render_reverse_variant
