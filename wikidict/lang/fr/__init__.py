"""French language."""

import re
from functools import lru_cache

from ... import lang, utils
from ...lang.pl import extract_templates
from . import variant_handlers as variant_handlers_mod
from .template_adapters import adapters as template_adapters  # noqa: F401
from .template_overrides import overrides as template_overrides  # noqa: F401
from .variant_handlers import handlers as variant_handlers  # noqa: F401

LANG = __name__.rsplit(".", 1)[-1]

random_word_url = "https://fr.wiktionary.org/wiki/Sp%C3%A9cial:RandomRootpage"

template_trans = "Modèle"

# https://fr.wiktionary.org/wiki/Wiktionnaire:Liste_des_sections_de_types_de_mots
section_patterns = ("#", r"\*")
section_sublevels = (3, 4, 5)
head_sections = (
    "{{langue|fr}}",
    "{{langue|conv}}",
    # "{{caractère}}",  # See #2634
)
etyl_section = ("{{s|étymologie}}",)
core_sections = [
    "abréviations",
    "adjectif démonstratif",
    "adjectif exclamatif",
    "adjectif indéfini",
    "adjectif interrogatif",
    "adjectif numéral",
    "adjectif possessif",
    "adjectif relatif",
    "adjectif",
    "adj",
    "adverbe indéfini",
    "adverbe interrogatif",
    "adverbe relatif",
    "adverbe",
    "article",
    "article défini",
    "article indéfini",
    "article partitif",
    "conjonction de coordination",
    "conjonction",
    "déterminant démonstratif",
    "déterminant possessif",
    "erreur",
    "infixe",
    "interfixe",
    "interjection",
    # "lettre",  # See #2634
    "locution",
    "locution-phrase",
    "locution phrase",
    "nom commun",
    "nom propre",
    "nom scientifique",
    "nom",
    "numéral",
    "onomatopée",
    "particule",
    "phrase",
    "postposition",
    "pronom démonstratif",
    "pronom indéfini",
    "pronom interrogatif",
    "pronom personnel",
    "pronom possessif",
    "pronom relatif",
    "pronom",
    "proverbe",
    "préfixe",
    "préposition",
    "substantif",
    "suffixe",
    "symbole",
    "variante typographique",
    "vocabulaire",
    "verbe",
]
sections = (
    *etyl_section,
    *[f"{{{{s|{section}|conv" for section in core_sections],
    *[f"{{{{s|{section}|fr|" for section in core_sections],
    *[f"{{{{s|{section}|fr}}" for section in core_sections],
    *[f"{{{{s|{section}|num" for section in core_sections],
    "{{s|synonymes}",
    # "{{s|variantes}",
    # "{{s|caractère}",  # See #2634
)

variant_templates = (
    "{{fr-verbe-flexion",
    "{{flexion",
)

reverse_variant_titles = (
    "{{fr-accord-",
    "{{fr-adj-",
    "{{fr-conj-",
    "{{fr-rég",
    "{{fr-tab",
)
reverse_variant_templates = ("{{rev-flexion",)


definitions_to_ignore = (
    "{doute",
    "{ébauche",
    "{exemple|",
)

# https://fr.wiktionary.org/wiki/Wiktionnaire:Liste_de_tous_les_mod%C3%A8les/Bandeaux
templates_ignored = (
    "{{?",
    "{{créer-séparément",
    "{{exemple",
    "{{ébauche",
    "{{écouter",
    "{{étymologie-chinoise-SVG",
    "{{lire en ligne",
    "{{préciser",
    "{{R:",
    "{{RÉF",
    "{{réf",
    "{{refnec",
    "{{source",
    "{{Source-wikt",
    "{{trier",
    "{{vérifier",
    "{{voir",
    "{{Wikisource",
)


@lru_cache
def cache_gender_pattern(locale: str) -> re.Pattern[str]:
    return re.compile(rf"\{{\{{([fmpinvar]++)(?:[ ]\?\|{locale})*+\}}\}}")


def find_genders(code: str, locale: str) -> list[str]:
    """
    >>> find_genders("", LANG)
    []
    >>> find_genders("'''-eresse''' {{pron|(ə).ʁɛs|fr}} {{f}}", LANG)
    ['f']
    >>> find_genders("'''42''' {{pron|ka.ʁɑ̃t.dø|fr}} {{invar}}", LANG)
    ['inv']
    >>> find_genders("'''42''' {{pron|ka.ʁɑ̃t.dø|fr}} {{i}}", LANG)
    []
    >>> find_genders("'''42''' {{pron|ka.ʁɑ̃t.dø|fr}} {{pp}}", LANG)
    []
    >>> find_genders("'''pinyin''' {{pron|pin.jin|fr}} {{m}} {{invar}}", LANG)
    ['inv', 'm']
    >>> find_genders("'''silicone''' {{pron|si.li.kon|fr}} {{f}} (composé de silicium de formule R2SiO) {{m}} (polymère).", LANG)
    ['f', 'm']
    """
    res: set[str] = set()
    patterns = cache_gender_pattern(locale)
    for line in code.splitlines():
        if not line.startswith("'''"):
            continue
        for gender in patterns.findall(code):
            if "".join(sgen := sorted(gender)) == "fm":
                res.update(sgen)
            elif gender == "invar":
                res.add("inv")
            elif gender not in {"i", "pp"}:
                res.add(gender)
    return utils.unique(sorted(res))


@lru_cache
def cache_pron_pattern(locale: str) -> re.Pattern[str]:
    return re.compile(rf"\{{\{{pron(?:\|lang={locale})?\|([^}}\|]++)")


def find_pronunciations(code: str, locale: str) -> list[str]:
    r"""
    >>> find_pronunciations("", LANG)
    []
    >>> find_pronunciations("'''a''' {{pron|ɑ|fr}}", LANG)
    ['\\ɑ\\']
    >>> find_pronunciations("'''a''' {{pron|ɑ|fr}}, {{pron|a|fr}}", LANG)
    ['\\ɑ\\']
    >>> find_pronunciations("{{pron|un|fr} {{pron|ɔ̃|fr}}\n'''fongus''' {{pron|fɔ̃.ɡys|fr}} {{m}}", LANG)
    ['\\fɔ̃.ɡys\\']
    >>> find_pronunciations("'''papa''' {{pron|paˈpa|conv}}", LANG)
    ['\\paˈpa\\']
    """
    for line in code.splitlines():
        if not line.startswith("'''"):
            continue
        for pron in cache_pron_pattern(locale).findall(line):
            return [f"\\{pron}\\"]
    return []


ALL_FORMS = [
    "féminin de",
    "féminin singulier",
    "masculin singulier",
    "masculin et féminin pluriel",
    "masculin ou féminin pluriel",
    "participe présent",
    "pluriel d",
    "un des pluriels d",
    "pluriel habituel",
    "pluriel inhabituel",
]
FORMS = "|".join(ALL_FORMS)
START = rf"^(?:{'|'.join(section_patterns)})[ ]*+'*+"
PATTERNS = [
    # ''Agglutination de la deuxième personne du singulier de l’impératif présent du verbe'' {{lien|agguagliare|it}}'' avec le pronom personnel masculin singulier'' {{lien|lo|it|sens=le}}.
    re.compile(
        r"(?i).+(?:première|deuxième|troisième) personne du (?:pluriel|singulier).+du verbe''\s*+\{\{lien\|([^\|}]++)"
    ),
    # ''Agglutination du verbe'' {{lien|sparlare|it}} ''avec le pronom personnel féminin singulier'' {{lien|la|it}}.
    re.compile(r"(?i).+Agglutination du verbe''\s*+\{\{lien\|([^\|}]++)"),
    # ''Agglutination du participe présent au féminin singulier du verbe'' {{lien|interpolare|it}} ''avec le pronom'' {{lien|mi|it|sens=me}}
    re.compile(r"(?i).+(?:(?:masculin|féminin) \(?(?:pluriel|singulier)\)?) du verbe''\s*+\{\{lien\|([^\|}]++)"),
    # ''Féminin singulier de'' {{lien|terne|fr}}.
    # ''Féminin (singulier) de'' {{lien|terne|fr}}.
    re.compile(r"(?i).+(?:(?:masculin|féminin) \(?(?:pluriel|singulier)\)?).*'\s*+\{\{lien\|([^\|}]++)"),
    # ''Participe passé masculin singulier du verbe'' [[pouvoir]].
    # ''Participe passé masculin (singulier) du verbe'' [[pouvoir]].
    re.compile(r"(?i).+(?:(?:masculin|féminin) \(?(?:pluriel|singulier)\)?).*'\s*+\[\[([^\]#]++)(?:#.+)?\]\]"),
    # ''Pluriel de ''[[anisophylle]]''.''
    re.compile(rf"(?i)(?:{FORMS}).*'\s*+\[\[([^\]#]++)(?:#.+)?\]\]"),
    # ''Pluriel de'' {{lien|anisophylle|fr}}.
    re.compile(rf"(?i)(?:{FORMS}).*'\s*+\{{\{{lien\|([^\|\}}]++)"),
    # ''Pluriel'' ''de ''[[nécrophage]].
    re.compile(r"(?i)(?:féminin|masculin|pluriel)'++\s++'++de.*'\s*+\[\[([^\]#]++)(?:#.+)?]]"),
    # ''Troisième personne du pluriel de l’indicatif imparfait du verbe'' [[venir]].
    # ''Forme de la deuxième personne du singulier de l’impératif [[mange]], de'' [[manger]], employée devant [[en]] et [[y]].
    re.compile(
        r"(?i)(?:(?:Forme de la )?(?:première|deuxième|troisième) personne du (?:pluriel|singulier)).*'\s*+\[\[([^\]#]++)(?:#.+)?\]\]"
    ),
    # ''Troisième personne du singulier du subjonctif présent du verbe'' {{lien|venir|fr}}.
    re.compile(
        r"(?i)(?:(?:Forme de la )?(?:première|deuxième|troisième) personne du (?:pluriel|singulier)).*'\s*+\{\{lien\|([^\|}]++)"
    ),
]
# For each pattern of `PATTERNS`, groups of text it cannot match without (casefolded): one text of each group.
# Checking them first is much faster than running the patterns, which are quadratic in the length of the line.
_PERSON = ("première", "deuxième", "troisième")
_GENDER = ("masculin", "féminin")
_NUMBER = ("pluriel", "singulier")
PATTERNS_REQUIRED: list[tuple[tuple[str, ...], ...]] = [
    (_PERSON, ("personne du ",), _NUMBER, ("du verbe''",), ("{{lien|",)),
    (("agglutination du verbe''",), ("{{lien|",)),
    (_GENDER, _NUMBER, (" du verbe''",), ("{{lien|",)),
    (_GENDER, _NUMBER, ("{{lien|",)),
    (_GENDER, _NUMBER, ("[[",)),
    (tuple(ALL_FORMS), ("[[",)),
    (tuple(ALL_FORMS), ("{{lien|",)),
    (("féminin", "masculin", "pluriel"), ("de",), ("[[",)),
    (_PERSON, ("personne du ",), _NUMBER, ("[[",)),
    (_PERSON, ("personne du ",), _NUMBER, ("{{lien|",)),
]
RE_CLEANUPS = [
    # <li value="2"> → ''
    (re.compile(r"(?m)<li [^>]++>"), ""),
    # {{sinogram-noimg|... → '# {{sinogram-noimg|...'
    (re.compile(r"(?m)^\{\{sinogram-noimg"), "# {{sinogram-noimg"),
]


def adjust_wikicode(
    code: str,
    locale: str,
    *,
    templates_status: list[tuple[str, str]] | None = None,
    word: str = "",
) -> str:
    # sourcery skip: inline-immediately-returned-variable
    r"""
    >>> adjust_wikicode('== {{langue|fr}} ==\n<li value="2"> Qui a rapport avec un type de [[discours]].', LANG)
    '== {{langue|fr}} ==\n Qui a rapport avec un type de [[discours]].'

    >>> adjust_wikicode("== {{langue|fr}} ==\n{{sinogram-noimg|它|\\nclefhz1=宀|clefhz2=2|\\nnbthz1=1-5|nbthz2=5|\\nm4chz1=3|m4chz2=3071<sub>1</sub>|\\nunihz=5B83|\\ngbhz1= |gbhz2=-|\\nb5hz1=A1|b5hz2=A5A6|\\ncjhz1=J|cjhz2=十心|cjhz3=JP}}", LANG)
    '== {{langue|fr}} ==\n# {{sinogram-noimg|它|\\nclefhz1=宀|clefhz2=2|\\nnbthz1=1-5|nbthz2=5|\\nm4chz1=3|m4chz2=3071<sub>1</sub>|\\nunihz=5B83|\\ngbhz1= |gbhz2=-|\\nb5hz1=A1|b5hz2=A5A6|\\ncjhz1=J|cjhz2=十心|cjhz3=JP}}'

    >>> adjust_wikicode("== {{langue|fr}} ==\n* ''Féminin (singulier) de'' {{lien|terne|fr}}.", LANG)
    '== {{langue|fr}} ==\n# {{flexion|terne}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Féminin singulier de'' {{lien|terne|fr}}.", LANG)
    '== {{langue|fr}} ==\n# {{flexion|terne}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n#''Féminin singulier de l’[[adjectif]]'' [[pressant]].", LANG)
    '== {{langue|fr}} ==\n# {{flexion|pressant}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n#''Féminin (singulier) de '' [[chacun]].", LANG)
    '== {{langue|fr}} ==\n# {{flexion|chacun}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Pluriel de ''[[anisophylle]]''.''", LANG)
    '== {{langue|fr}} ==\n# {{flexion|anisophylle}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Pluriel de'' [[antiproton#fr|antiproton]].", LANG)
    '== {{langue|fr}} ==\n# {{flexion|antiproton}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Pluriel de'' {{lien|anisophylle|fr}}.", LANG)
    '== {{langue|fr}} ==\n# {{flexion|anisophylle}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Pluriel'' ''de ''[[nécrophage]].", LANG)
    '== {{langue|fr}} ==\n# {{flexion|nécrophage}}'

    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Troisième personne du pluriel de l’indicatif imparfait du verbe'' [[venir#fr|venir]].", LANG)
    '== {{langue|fr}} ==\n# {{flexion|venir}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Troisième personne du pluriel de l’indicatif imparfait du verbe'' [[venir]].", LANG)
    '== {{langue|fr}} ==\n# {{flexion|venir}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Participe passé masculin singulier du verbe'' [[pouvoir]].", LANG)
    '== {{langue|fr}} ==\n# {{flexion|pouvoir}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Participe passé masculin singulier du verbe'' [[pouvoir#fr|pouvoir]].", LANG)
    '== {{langue|fr}} ==\n# {{flexion|pouvoir}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Forme de la deuxième personne du singulier de l’impératif [[mange]], de'' [[manger]], employée devant [[en]] et [[y]].", LANG)
    '== {{langue|fr}} ==\n# {{flexion|manger}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Troisième personne du singulier du subjonctif présent du verbe'' {{lien|manger|fr}}.", LANG)
    '== {{langue|fr}} ==\n# {{flexion|manger}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''[[troisième personne du singulier|Troisième personne du singulier]] du [[subjonctif présent]] du [[verbe auxiliaire]] '' [[avoir]].", LANG)
    '== {{langue|fr}} ==\n# {{flexion|avoir}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n#''Ancienne forme de la troisième personne du pluriel de l’indicatif imparfait du verbe'' [[venir]] (on écrit maintenant ''[[venaient]]'').", LANG)
    "== {{langue|fr}} ==\n#''Ancienne forme de la troisième personne du pluriel de l’indicatif imparfait du verbe'' [[venir]] (on écrit maintenant ''[[venaient]]'')."

    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Pluriel de'' {{lien|anisophylle|fr}}.\n*''Pluriel de'' {{lien|anisophylle|fr}}.", LANG)
    '== {{langue|fr}} ==\n# {{flexion|anisophylle}}\n# {{flexion|anisophylle}}'

    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Agglutination du participe présent au féminin singulier du verbe'' {{lien|interpolare|it}} ''avec le pronom'' {{lien|mi|it|sens=me}}.", LANG)
    '== {{langue|fr}} ==\n# {{flexion|interpolare}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Agglutination de la deuxième personne du singulier de l’impératif présent du verbe'' {{lien|agguagliare|it}}'' avec le pronom personnel masculin singulier'' {{lien|lo|it|sens=le}}.", LANG)
    '== {{langue|fr}} ==\n# {{flexion|agguagliare}}'
    >>> adjust_wikicode("== {{langue|fr}} ==\n# ''Agglutination du verbe'' {{lien|sparlare|it}} ''avec le pronom personnel féminin singulier'' {{lien|la|it}}.", LANG)
    '== {{langue|fr}} ==\n# {{flexion|sparlare}}'
    """
    for pattern, rpl in RE_CLEANUPS:
        code = pattern.sub(rpl, code)

    # Simplify genders
    if "{{msing}}" in code:
        code = code.replace("{{msing}}", "{{m}}")

    #
    # Variants
    #

    lines: list[str] = []
    for line in code.splitlines():
        if re.match(START, line) and "Ancienne forme" not in line and "Forme courante" not in line:
            folded = line.casefold()
            for pattern, required in zip(PATTERNS, PATTERNS_REQUIRED, strict=True):
                if not all(any(text in folded for text in group) for group in required):
                    continue
                line, count = pattern.subn(r"##\1##", line, count=1)
                if count:
                    parts = line.split("##", 2)
                    line = f"# {{{{flexion|{parts[1]}}}}}"
                    break
        lines.append(line)
    code = "\n".join(lines)

    #
    # Reverse variants
    #

    interesting_reverse_variant_titles = lang.reverse_variant_titles[locale]
    if any(tpl in code for tpl in interesting_reverse_variant_titles):
        lines.clear()
        in_tpl = False
        tpl_code = ""

        for line in code.splitlines():
            if line.startswith(interesting_reverse_variant_titles):
                in_tpl = True

            if in_tpl:
                tpl_code += line
                if tpl_code.count("{") == tpl_code.count("}"):
                    in_tpl = False
                    for tpl_sub in extract_templates(tpl_code):
                        tpl_name = tpl_sub[2 : max(0, tpl_sub.find("|")) or tpl_sub.find("}")].strip(" \u200e")
                        variant_handlers_mod.append_to_reverse_variants(tpl_name)
                        forms = utils.process_templates(
                            word,
                            tpl_sub,
                            locale,
                            templates_status=templates_status,
                            variant_only=True,
                        )
                        lines.extend(f"# {{{{rev-flexion|{form}}}}}" for form in sorted(forms.split("|")))
                    tpl_code = ""
            else:
                lines.append(line)
        code = "\n".join(lines)

    return "\n".join(lines)


def test_regressions() -> None:
    """
    >>> from ... import context

    >>> _ = context.reset(LANG)

    Issue #2716:
    >>> context.new_word("magnéton de Bohr")
    >>> context.expand("{{unité|μ<sub>B</sub>}}", LANG)
    'μ<sub>B</sub>'
    """
