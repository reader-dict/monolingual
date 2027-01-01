"""Lithuanian language."""

import re
from collections import defaultdict
from functools import cache

from ... import context, lang, utils
from . import variant_handlers as variant_handlers_mod
from .template_adapters import adapters as template_adapters  # noqa: F401
from .variant_handlers import handlers as variant_handlers  # noqa: F401

LANG = __name__.rsplit(".", 1)[-1]

random_word_url = "https://lt.wiktionary.org/wiki/Specialus:Atsitiktinis_puslapis"

template_trans = "Šablonas"

section_patterns = ("#", r"\*")
sublist_patterns = ("#", r"\*", ":")
section_sublevels = (3, 4)
head_sections = ("{{ltv}}",)
etyl_section = ("etimologija",)
sections = (
    *etyl_section,
    "artikelis",  # article
    "būdvardis",  # adjective
    "būdinys",  # adverb
    "daiktavardis",  # noun
    "dalyvis",  # participle
    "dalelytė",  # particle
    # "išraiškos arba posakiai",  # expressions or sayings
    "įvardis",  # pronoun
    "jungtukas",  # connector
    # "jaustukas",  # emoticon, see #2634
    "padalyvis",  # participle
    "prielinksnis",  # preposition
    "priešdėlis",  # prefix
    "prieveiksmis",  # adverb
    "pusdalyvis",  # participle
    # "raidė",  # letter, see #2634
    "santrumpa",  # abbreviation
    "simboliai",  # symbols
    "simbolis",  # symbol
    "sinonimai",  # synonym
    "skaitvardis",  # numerical
    "veiksmažodis",  # verb
    "žodžių junginys",  # phrase
)

variant_templates = ("{{flexion",)

reverse_variant_titles = (
    "{{ltbdv",
    "{{ltbdn",
    "{{ltdkt",
    "{{ltdlv",
    "{{ltpdlv",
    "{{ltpsdlv",
    "{{ltvks",
)
reverse_variant_templates = ("{{rev-flexion",)

templates_ignored = (
    "{{bot-entry",
    "{{etimologija-stub",
)


RE_GENDERS = re.compile(r"\{\{([fm]++)\}\}")


def find_genders(code: str, locale: str) -> list[str]:
    """
    >>> find_genders("", LANG)
    []

    >>> find_genders("{{ltdkt}} {{f}}", LANG)
    ['f']
    >>> find_genders("{{ltdkt}} {{m}}", LANG)
    ['m']

    >>> find_genders("(<i>mot. g.</i>)", LANG)
    ['f']
    >>> find_genders("(<i>vyr. g.</i>)", LANG)
    ['m']
    """
    res: list[str] = RE_GENDERS.findall(code)
    if "(<i>mot. g.</i>)" in code:
        res.append("f")
    if "(<i>vyr. g.</i>)" in code:
        res.append("m")
    return utils.unique(res)


def find_pronunciations(
    code: str, locale: str, *, pattern: re.Pattern[str] = re.compile(r"\{IPA\|([^}]++)")
) -> list[str]:
    """
    >>> find_pronunciations("", LANG)
    []
    >>> find_pronunciations("{{IPA|[ˈsʲæːnɐs]}}", LANG)
    ['[ˈsʲæːnɐs]']
    """
    return utils.flatten(pattern.findall(code))


RE_CLEANUPS = [
    (re.compile(r"<br clear=all[ ]*+/?>"), ""),
]

# Tables of the forms of a word, ending with "* žr. [[pagr. f.]] [[vyr. g.]] '''BASE FORM'''", that
# `render_reverse_variant()` turns into "SKIP WORD" when the base form is another page.
# Template → (prefix of the templates rendering it, default `tipas`, allowed arguments)
OTHER_FORM_TABLES = {
    "ltdlv": ("lt-dlv", "įvard", {"tipas", "forma", "dalis", "šakn", "pform", "pformm", "skiem"}),
    "ltbdv": ("lt-bdv", "neįvard", {"tipas", "forma", "šakn", "pform", "pformm", "ppform", "skiem"}),
}
# The templates rendering those tables, and the line they end with
OTHER_FORM_LEAVES = ("lt-dlv-įvard-f", "lt-bdv-įvard-f", "lt-bdv-neįvard-f", "lt-bdv-įvard-laips-f")
OTHER_FORM_LINE = "|* žr. [[pagr. f.]] [[vyr. g.]] '''{{{pform}}}'''"
RE_OTHER_FORM_PFORM = re.compile(r"\[\[([^\[\]{}|#<>]++)\]\]")


@cache
def renders_other_form_line(prefix: str, tipas: str, forma: str) -> bool:
    """Return True when the `{prefix}-{tipas}-{forma}` template passes `pform` to one of `OTHER_FORM_LEAVES`,
    which ends with `OTHER_FORM_LINE`.

    The templates are read from the database: if they change, the tables are expanded as usual.
    """
    ctx = context.get_ctx().ctx
    if not (page := ctx.get_page(f"Šablonas:{prefix}-{tipas}-{forma}", 10)) or not page.body:
        return False
    body = page.body.lstrip()
    leaf = next((leaf for leaf in OTHER_FORM_LEAVES if body.startswith(f"{{{{{leaf}\n")), "")
    if not leaf or "|pform={{#ifeq:{{{pform|}}}||" not in body:
        return False
    return bool((page := ctx.get_page(f"Šablonas:{leaf}", 10)) and page.body and OTHER_FORM_LINE in page.body)


def is_other_form_table(tpl_code: str, word: str) -> bool:
    """Return True when the forms table `tpl_code` is known to give "SKIP WORD" for `word`, without expanding it:
    its base form (`pform`) is another existing page. Anything unusual returns False, and the table is expanded as usual.

    >>> tpl = "{{ltdlv|tipas=įvard|forma=f-as|šakn=abejotin|pform=[[abejotinas]]|pformm=[[abejotina]]}}"

    The base form is the word itself:
    >>> is_other_form_table(tpl, "abejotinas")
    False

    Unknown template, unknown argument, missing `forma` or `pform`, `pform` not a link, nested template:
    >>> is_other_form_table(tpl.replace("ltdlv", "ltdkt"), "abejotinu")
    False
    >>> is_other_form_table(tpl.replace("}}", "|žodis=abejotinu}}"), "abejotinu")
    False
    >>> is_other_form_table(tpl.replace("forma=f-as|", ""), "abejotinu")
    False
    >>> is_other_form_table(tpl.replace("pform=[[abejotinas]]|", ""), "abejotinu")
    False
    >>> is_other_form_table(tpl.replace("[[abejotinas]]", "abejotinas"), "abejotinu")
    False
    >>> is_other_form_table(tpl.replace("šakn=abejotin", "šakn={{x}}"), "abejotinu")
    False
    """
    if not tpl_code.startswith("{{") or not tpl_code.endswith("}}") or "{{" in tpl_code[2:] or "<" in tpl_code:
        return False
    name, *parts = tpl_code[2:-2].split("|")
    if (table := OTHER_FORM_TABLES.get(name.strip())) is None:
        return False
    prefix, default_tipas, allowed = table
    args: dict[str, str] = {}
    for part in parts:
        key, sep, value = part.partition("=")
        if not sep or (key := key.strip()) not in allowed or key in args or value.count("[[") != value.count("]]"):
            return False
        args[key] = value.strip()
    if not (forma := args.get("forma")) or not (pform := RE_OTHER_FORM_PFORM.fullmatch(args.get("pform", ""))):
        return False
    original = variant_handlers_mod.remove_stress_marks(pform[1].strip())
    if original == variant_handlers_mod.remove_stress_marks(word) or not variant_handlers_mod.has_page(original):
        return False
    # As in MediaWiki, the default value is used only when the argument is missing
    return renders_other_form_line(prefix, args.get("tipas", default_tipas), forma)


def adjust_wikicode(
    code: str,
    locale: str,
    *,
    templates_status: list[tuple[str, str]] | None = None,
    word: str = "",
) -> str:
    r"""
    >>> adjust_wikicode("<br clear=all>", LANG)
    ''
    >>> adjust_wikicode("<br clear=all >", LANG)
    ''
    >>> adjust_wikicode("<br clear=all/>", LANG)
    ''
    >>> adjust_wikicode("<br clear=all />", LANG)
    ''

    >>> adjust_wikicode("----", LANG)
    ''

    >>> adjust_wikicode("'''[[foo]]'''", LANG, word="foo")
    ''
    >>> adjust_wikicode("'''[[foo]]''' - ", LANG, word="foo")
    ''

    >>> adjust_wikicode("== {{ltv}} ==\n=== ''Daiktavardis'' ===\n==== Etimologija ====\n{{Žodžiai|jung}}\n*[[Antigva]]\n*[[Barbuda]]", LANG, word="foo")
    "== {{ltv}} ==\n=== ''Daiktavardis'' ===\n==== Etimologija ===="

    >>> adjust_wikicode("== {{ltv}} ==\n=== ''Daiktavardis'' ===\n'''Žodžių junginį sudaro žodžiai:'''\n* {{t+|lt|būtasis}}\n* {{t+|lt|laikas}}", LANG, word="foo")
    "== {{ltv}} ==\n=== ''Daiktavardis'' ==="

    >>> from ... import context
    >>> _ = context.reset(LANG)

    >>> context.new_word("Kvietkauskas")
    >>> adjust_wikicode("== {{ltv}} ==\n=== ''Daiktavardis'' ===\n{{ltdkt|forma=f-{{{forma|vyr-1l-as}}}|tikr=tikr|šakn=Kvietkausk|šakn2={{{sakn2}}}}}", LANG, word="Kvietkauskas")
    "== {{ltv}} ==\n=== ''Daiktavardis'' ===\n# {{rev-flexion|Kvietkauskai}}\n# {{rev-flexion|Kvietkauskais}}\n# {{rev-flexion|Kvietkauskams}}\n# {{rev-flexion|Kvietkauske}}\n# {{rev-flexion|Kvietkausko}}\n# {{rev-flexion|Kvietkausku}}\n# {{rev-flexion|Kvietkauskui}}\n# {{rev-flexion|Kvietkauskuose}}\n# {{rev-flexion|Kvietkauskus}}\n# {{rev-flexion|Kvietkauską}}\n# {{rev-flexion|Kvietkauskų}}\n{{m}}"
    """
    # Drop "see also" inline text
    lines: list[str] = []
    in_section = False
    for line in code.splitlines():
        if "{{Žodžiai" in line or "Žodžių junginį" in line or "Santrumpą sudaro" in line:
            in_section = True
            continue
        if in_section:
            if line.startswith("*"):
                continue
            in_section = False
        lines.append(line)
    code = "\n".join(lines)

    # Remove uninteresting sections that would mess with genders finding
    lines.clear()
    in_section = False
    for line in code.splitlines():
        if line.startswith("===="):
            in_section = "Išraiškos" in line or "Antonimai" in line
        elif line.startswith("<br clear"):
            in_section = False
        if not in_section:
            lines.append(line)
    code = "\n".join(lines)

    # More clean-up
    for pattern, rpl in RE_CLEANUPS:
        code = pattern.sub(rpl, code)
    code = code.replace("----", "")
    code = code.replace(f"'''[[{word}]]''' - ", "")
    code = code.replace(f"'''[[{word}]]'''", "")

    #
    # Reverse variants
    #

    interesting_reverse_variant_titles = lang.reverse_variant_titles[locale]
    interesting_reverse_variant_titles_alone = tuple(f"{t}}}}}" for t in interesting_reverse_variant_titles)
    if any(tpl in code for tpl in interesting_reverse_variant_titles):
        cleaned: list[str] = []
        in_tpl = False
        tpl_code = ""
        table_count = 0
        own_lines: set[str] = set()
        orphan_lines: set[str] = set()

        for line in code.splitlines():
            if line.startswith(interesting_reverse_variant_titles) and not line.startswith(
                interesting_reverse_variant_titles_alone
            ):
                in_tpl = True

            if in_tpl:
                tpl_code += line
                if tpl_code.count("{") == tpl_code.count("}"):
                    in_tpl = False
                    tpl_code = tpl_code.rsplit("}}", 1)[0]
                    tpl_code += "}}"

                    if "{{{" in tpl_code:
                        forms = variant_handlers_mod.render_reverse_variant(tpl_code, [], defaultdict(str), word)
                    elif is_other_form_table(tpl_code, word):
                        # A form of another word: same result as expanding the table, much faster
                        forms = "SKIP WORD"
                    else:
                        tpl_name = (
                            tpl_code[2 : max(0, tpl_code.find("|")) or tpl_code.find("}")].strip().strip("\u200e")
                        )
                        variant_handlers_mod.append_to_reverse_variants(tpl_name)
                        forms = utils.process_templates(
                            word,
                            tpl_code,
                            locale,
                            templates_status=templates_status,
                            variant_only=True,
                        )

                    if forms:
                        parts = sorted(forms.split("|"))
                        is_orphan = variant_handlers_mod.ORPHAN in parts
                        # The gender can be derived from the reverse variants table
                        new_lines = [
                            form
                            if "g.</i>" in form or form.startswith("{{") or form == "SKIP WORD"
                            else f"# {{{{rev-flexion|{form}}}}}"
                            for form in parts
                            if form != variant_handlers_mod.ORPHAN
                        ]
                        cleaned.extend(new_lines)
                        if forms != "SKIP WORD":
                            (orphan_lines if is_orphan else own_lines).update(new_lines)
                    tpl_code = ""
                    table_count += 1
            else:
                cleaned.append(line)

        # We do not want to keep variants since they all are copy-paste of the base form
        if table_count > 0 and cleaned.count("SKIP WORD") == table_count:
            return ""

        # `lietas` is not a form of `lietus`, even if the page of the latter has a table for the former
        if own_lines and (to_drop := orphan_lines - own_lines):
            cleaned = [line for line in cleaned if line not in to_drop]

        code = "\n".join(cleaned)

    return code
