"""Hungarian language."""

import re
from functools import lru_cache

from .template_adapters import adapters as template_adapters  # noqa: F401
from .variant_handlers import handlers as variant_handlers  # noqa: F401

LANG = __name__.rsplit(".", 1)[-1]

random_word_url = "https://hu.wiktionary.org/wiki/Speci%C3%A1lis:Lap_tal%C3%A1lomra"

module_trans = "Modul"
template_trans = "Sablon"

sublist_patterns = ("#", ":")
section_sublevels = (3, 4, 5)
head_sections = ("hu",)
etyl_section = ("etimológia",)
sections = (
    *etyl_section,
    # "betű",  # letter, see #2634
    "előtag",  # prefix
    "fokozott melléknév",  # "intensified adjective"?
    "földrajzi név",  # graphical name
    "főnév",  # noun
    # "gyök",  # root
    "használat",  # usage note
    "határozószó",  # adverb
    "ige",  # verb
    "indulatszó",  # interjection
    "kérdő névmás",  # interrogative pronoun
    "kifejezés",  # expression
    "kötőszó",  # conjunction
    "közmondás",  # proverb
    "melléknév",  # adjective
    "mondatszó",  # sentence
    "mozaikszó",  # acronym
    "mutató névmás",  # demonstrative pronoun
    "névelő",  # article
    "névmás",  # pronoun
    "névutó",  # postposition
    "ragozás",  # inflection
    "rendszertani név",  # taxonomic name
    "rövidítés",  # contraction
    "szimbólum",  # symbol
    "számjegy",  # digit
    "számnév",  # numeral
    "származékok",  # derived terms
    "személyes névmás",  # personal pronoun
    "szinonimák",  # synonyms
    "szókapcsolat",  # phrase
    "szólás",  # idiomatic expression
    "többes számú főnév",  # plural noun
    "toldalék",  # affix
    "tulajdonnév",  # proper noun
)

variant_templates = (
    "{{flexion",
    # Form-of templates: the word is a form of another one
    "{{accusative of",
    "{{felsőfok",  # superlative
    "{{form of",
    "{{hunmultE3",  # past tense
    "{{inflection of",
    "{{középfok",  # comparative
    "{{nonstandard spelling of",
    "{{plural of",
    "{{többesszám",  # plural
)

reverse_variant_templates = ("{{rev-flexion",)

definitions_to_ignore = (
    "[[?]]",
    ":Kategória:",
)

# The headings are written by templates: `{{hunfn}}` → `{{hun}}` → `{{címszó-nyelvkód|hu}}` (`==hu==`) …
pre_expand = True
pre_expand_templates = (
    # Lists of derived terms, without heading
    "igekot",
    # Inflection tables: the forms are taken from them (see `adjust_wikicode()`)
    "*-birt*",
    "*-conj*",
    "*-fn*",
)
# Boxes at the top of the pages (taken from Wikipedia): never needed, and slow to expand
pre_expand_skipped = r"(?i)infobox|^[^:]+:(?:species|chem|drug|taxo|auto)box\b"


@lru_cache
def cache_pron_pattern(locale: str) -> re.Pattern[str]:
    return re.compile(r"&#32;[\[/][ ]*([^\]/]++)")


def find_pronunciations(code: str, locale: str) -> list[str]:
    """
    >>> find_pronunciations("", LANG)
    []

    >>> find_pronunciations("* [[w:Nemzetközi fonetikai ábécé|IPA]]:&#32;[ ˈpɒrɒjiːbɒ]", LANG)
    ['[ˈpɒrɒjiːbɒ]']

    >>> find_pronunciations("* [[w:Nemzetközi fonetikai ábécé|IPA]]:&#32;/ˈpɒrɒjiːbɒ/", LANG)
    ['[ˈpɒrɒjiːbɒ]']
    """
    return [f"[{pron}]" for pron in cache_pron_pattern(locale).findall(code)]


RE_CLEANUPS = [
    # `==hu==\n\n# ...` → `==hu==\n===Főnév===\n# ...`
    (re.compile(r"(?m)^==([^=]+)==\n\n#"), r"==\1==\n===Főnév===\n#"),
    # `<sup><sup>te</sup></sup>` → ``
    (re.compile(r"<sup><sup>.+</sup></sup>"), ""),
    # `| [[encarrílate#Spanyol|encarrílate]]<br />[[encarrilate#Spanyol|encarrilate]]` → `| [[encarrílate#Spanyol|encarrílate]]\n| [[encarrilate#Spanyol|encarrilate]]`
    (re.compile(r"(?m)^(\|[^\]]++\]\])<br[ ]*/?>(\[\[[^\n]++)"), r"\1\n| \2"),
    # `| [[non#olasz|non]] [[sessualizzare#olasz|sessualizzàre]]` → `| [[sessualizzare#olasz|sessualizzàre]]`
    (re.compile(r"(?m)^\|[ ]*\[\[(me|ne|no|non|nos|os|se|te)#[^|]++\|\1\]\][ ]*([^\n]++)"), r"| \2"),
    # `# # definition` (a typo on some pages) → `# definition`
    (re.compile(r"(?m)^#[ ]*#[ ]+"), "# "),
    # Definitions with only a label (`# {{label|hu|gyógyszertan}}`) → ``
    (re.compile(r"(?m)^#[ ]*\{\{label[^}]++\}\}\s*$"), ""),
]
RE_VARIANTS = [
    # <i>[[hosszú#Magyar|hosszú]]</i> középfokú alakja
    # <i>[[diào#Mandarin|diào]]</i> nem sztenderd írásmódja
    # <i>[[scrivere#Olasz|scrivere]]</i> [[Appendix:Glossary#past_tense|múlt idő]] [[Appendix:Glossary#participle|melléknévi igenév]] alakja
    re.compile(r"#[ ]*<i>\[\[[^|]++\|([^\]]++)\]\]</i>.+(?:alakja|nem sztenderd írásmódja)")
]
# `[[form#Magyar|label]]`, `[[form|label]]`, or `[[form]]`: the target and the label
RE_REV_VARIANTS = re.compile(r"\[\[([^#|\[\]]++)(?:#[^|\]]*+)?(?:\|([^\]]*+))?\]\]")


def adjust_wikicode(
    code: str,
    locale: str,
    *,
    templates_status: list[tuple[str, str]] | None = None,
    word: str = "",
) -> str:
    # sourcery skip: inline-immediately-returned-variable
    r"""
    >>> adjust_wikicode("==hu==\n\n# ...", LANG)
    '==hu==\n===Főnév===\n# ...'

    >>> adjust_wikicode("<sup><sup>te</sup></sup>", LANG)
    ''
    >>> adjust_wikicode("<sup><sup>vos<sup>2</sup></sup></sup>", LANG)
    ''

    >>> adjust_wikicode("# # definition", LANG)
    '# definition'

    >>> adjust_wikicode("# {{label|hu|gyógyszertan}}", LANG)
    ''

    >>> adjust_wikicode("| [[encarrílate#Spanyol|encarrílate]]<br />[[encarrilate#Spanyol|encarrilate]]", LANG)
    '| [[encarrílate#Spanyol|encarrílate]]\n| [[encarrilate#Spanyol|encarrilate]]'

    >>> adjust_wikicode("| [[non#olasz|non]] [[sessualizzare#olasz|sessualizzàre]]", LANG)
    '| [[sessualizzare#olasz|sessualizzàre]]'

    >>> adjust_wikicode("| [[se#Spanyol|se]] [[encarrilen#Spanyol|encarrilen]]", LANG)
    '| [[encarrilen#Spanyol|encarrilen]]'
    """
    # `WORD` → ``
    code = re.sub(rf"(?m){re.escape(word)}$", "", code)

    for pattern, rpl in RE_CLEANUPS:
        code = pattern.sub(rpl, code)

    # Change derived terms/synonyms list type
    lines: list[str] = []
    in_section = False
    for line_ in code.splitlines():
        if not (line := line_.strip()):
            continue
        if line.startswith("="):
            in_section = "Származékok" in line or "Szinonimák" in line
        if in_section and line.startswith("*"):
            line = line.replace("*", "#", count=1)
        lines.append(line)
    code = "\n".join(lines)

    #
    # Variants
    #

    for pattern in RE_VARIANTS:
        code = pattern.sub(r"# {{flexion|\1}}", code)

    #
    # Reverse variants
    #

    # Inline table at the start of the code
    code_to_add_last: list[str] = []
    if code.startswith("{|"):  # and "[[nyelvtani eset|eset]]" in code:
        code_to_add_last = ["===Főnév==="]  # Noun
        in_section = True
        for raw_line in code.splitlines()[1:]:
            if not (line := raw_line.strip()):
                continue
            if line.endswith("|}"):
                break
            if not line.startswith('| bgcolor="#ffffff" |'):
                continue
            for form in line.split("|", 2)[-1].split("<br/>"):
                code_to_add_last.append(f"# {{{{rev-flexion|{form.strip()}}}}}")

    # Inline tables in the inflection POS
    if "Ragozás" in code:
        lines.clear()
        in_section = False
        for raw_line in code.splitlines():
            if not (line := raw_line.strip()):
                continue
            if line.startswith("="):
                in_section = "Ragozás" in line
            elif in_section:
                if not line.startswith("| ") or 'style="background:#EEEEEE"' in line:
                    continue
                # A cell can hold several forms (`[[gyűjtöm]]<br>''én téged/titeket''<br>[[gyűjtelek]]`): take its links
                if links := RE_REV_VARIANTS.findall(line):
                    forms = [target.strip() for target, _ in links]
                else:
                    forms = [line.strip("| []-").split("#", 1)[0]]
                lines.extend(f"# {{{{rev-flexion|{form}}}}}" for form in forms if form)
                continue
            lines.append(line)
        code = "\n".join(lines)

    # Inline tables in the conjugation POS
    if "Igeragozás" in code:
        lines.clear()
        in_section = False
        current_lines = code.splitlines()
        current_lines_len = len(current_lines)
        idx = 0
        while idx < current_lines_len:
            if not (line := current_lines[idx].strip()):
                idx += 1
                continue
            if line.startswith("="):
                in_section = "Igeragozás" in line
            elif in_section:
                if "segédige" in line:
                    # Skip the auxiliary at the next line
                    idx += 1
                if not line.startswith("| "):
                    idx += 1
                    continue
                for form1, form2 in RE_REV_VARIANTS.findall(line):
                    if (form1 := form1.strip()) and form1 != word:
                        lines.append(f"# {{{{rev-flexion|{form1}}}}}")
                    if (form2 := form2.strip()) and form2 not in (form1, word):
                        lines.append(f"# {{{{rev-flexion|{form2}}}}}")
                idx += 1
                continue
            lines.append(line)
            idx += 1
        code = "\n".join(lines)

    if code_to_add_last:
        code += "\n" + "\n".join(code_to_add_last)

    return code
