import re
import unicodedata
from collections import defaultdict
from functools import cache

from ... import context, utils


def render_variant(tpl: str, parts: list[str], data: defaultdict[str, str], word: str) -> str:
    """
    >>> render_variant("flexion", ["ensimesmar"], defaultdict(str), "")
    'ensimesmar'
    """
    return parts[0]


# Grave, acute, and tilde accents; and the dot kept above an accented "i", or "j"
RE_STRESS_MARKS = re.compile(r"[\u0300\u0301\u0303]|(?<=[ij])\u0307|(?<=[ij]\u0328)\u0307")
# The table of a masculine adjective ends with "* žr. [[pagr. f.]] [[mot. g.]] '''FEMININE FORM'''"
MASCULINE_BASE_FORM = "[[vyr. g.]] [[pagr. f.]]"
FEMININE_BASE_FORM = "* žr. [[pagr. f.]] [[mot. g.]]"


def remove_stress_marks(text: str) -> str:
    """Stress marks are only used in dictionaries, they are not part of the spelling.

    >>> remove_stress_marks("respùblika vaĩkas šalìs abažū̃ras vaikų̃ i̇́ į̇́")
    'respublika vaikas šalis abažūras vaikų i į'
    >>> remove_stress_marks("ąčęėįšųūž ĄČĘĖĮŠŲŪŽ")
    'ąčęėįšųūž ĄČĘĖĮŠŲŪŽ'
    """
    return unicodedata.normalize("NFC", RE_STRESS_MARKS.sub("", unicodedata.normalize("NFD", text)))


# Added to the forms of a table whose original word has no page
ORPHAN = "ORPHAN"
RE_ORIGINAL_WORD = re.compile(r"'''(?:\[\[)?+([^\[\]|']++)")


@cache
def has_page(title: str) -> bool:
    """Return True when there is a Lithuanian word at that page, and not a redirection, or a foreign word."""
    page = context.get_ctx().ctx.get_page(title, 0)
    return bool(page and not page.redirect_to and page.body and "{{ltv}}" in page.body)


RE_FIND_FORMS1 = re.compile(r"\[\[([^\]]++)\]\]")
RE_FIND_FORMS2 = re.compile(r"\| \[\[([^\]]++)\]\]")


def render_reverse_variant(tpl: str, parts: list[str], data: defaultdict[str, str], word: str) -> str:
    """
    >>> render_reverse_variant("rev-flexion", ["foo"], defaultdict(str), "")
    'foo'
    """
    if tpl == "rev-flexion":
        return parts[0]

    # We might pass the whole template code in `tpl` from `adjust_wikicode()` to workaround brackets parsing
    template = tpl if tpl.startswith("{{") else utils.reconstruct_tpl(tpl, parts, data)

    table = remove_stress_marks(context.expand(template, "lt"))
    table = table.replace(",<br/>", "\n| ")
    table = table.replace("| colspan=2 ", "")

    base_form = remove_stress_marks(word)
    forms: set[str] = set()
    is_orphan = False
    for line in table.splitlines():
        # Guess the gender, when available
        if line.startswith("'''"):
            if "[[mot. g.]]" in line:
                forms.add("{{f}}")
            if "[[vyr. g.]]" in line:
                forms.add("{{m}}")

        if line.startswith("* žr."):
            if line.startswith(FEMININE_BASE_FORM) and MASCULINE_BASE_FORM in table:
                # Already the original word
                continue
            # We want reverse variants for the original word only, unless it has no page
            if (original := RE_ORIGINAL_WORD.search(line)) and original[1] != base_form:
                if has_page(original[1]):
                    return "SKIP WORD"
                is_orphan = True
        elif line.startswith("* taip pat žr."):
            forms.update(RE_FIND_FORMS1.findall(line.split("'''")[1]))
        elif line.startswith("| ") and "style=" not in line:
            if "[[" in line:
                forms.update(RE_FIND_FORMS2.findall(line))
            else:
                forms.add(line.lstrip("| ").strip("'"))

    forms.discard(word)
    forms.discard("-")
    if is_orphan:
        forms.add(ORPHAN)

    return "|".join(sorted(forms))


handlers = {
    "flexion": render_variant,
    "rev-flexion": render_reverse_variant,
}


def append_to_reverse_variants(tpl: str) -> None:
    """Dynamically append a template to reverse variants templates."""
    if tpl in handlers:
        return
    handlers[tpl] = render_reverse_variant
