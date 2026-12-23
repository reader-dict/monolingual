"""Utilities for internal use."""

from __future__ import annotations

import logging
import os
import re
import unicodedata
from collections import defaultdict
from functools import cache, lru_cache, partial
from pathlib import Path
from typing import TYPE_CHECKING
from xml.etree import ElementTree

import jaconv
import regex
import wikitextparser
import ziamath

from . import constants, context, lang, part_of_speech, svg
from .hiero_utils import render_hiero

if TYPE_CHECKING:
    from collections.abc import Callable

KEEP_UNFINISHED = os.getenv("KEEP_UNFINISHED", "0") == "1"

# Font size in pixels used to render formulas, only its ratio to the rendered size matters
FORMULA_SIZE = 100
# Plain paths: no <symbol> and no IDs that would clash between the formulas of an article
ziamath.config.svg2 = False
# Parts of the chemical formulas in the mhchem syntax that `chem_to_tex()` handles
CHEM_TOKEN = re.compile(
    r"(?P<arrow> ?-> ?)|(?P<plus> \+ )|(?P<dot> ?[*·] ?|\.)|(?P<letters>[A-Za-z]+)|(?P<digits>\d+)"
    r"|(?P<charge>\^(?:\d*[+-]|\{\d*[+-]\})|[+-](?= |$))|(?P<bond>[-=#]|(?<![-=<])>|<(?![-=>]))"
    r"|(?P<bracket>[()\[\]|])"
    r"|(?P<comma>,)"
    r"|(?P<subscript>_(?:\{[^{}]*\}|[A-Za-z0-9]))"
    r"|(?P<prime>'+)"
    r"|(?P<escaped>\{[^{}]*\})"
    r"|(?P<styled>\\(?:math[a-z]+|text[a-z]*) *(?:\{[^{}]*\}|[A-Za-z0-9]+))"
    r"|(?P<command>\\[A-Za-z]+)"
    r"|(?P<space> +)"
)
# Parts after which digits are a coefficient, not a subscript
CHEM_COEFFICIENT_AFTER = {"", "arrow", "plus", "dot", "space"}
# Bonds, as mhchem draws them: no spacing around, # is a triple bond
CHEM_BONDS = {"-": "{-}", "=": "{=}", "#": r"{\equiv}", ">": "{>}", "<": "{<}"}

log = logging.getLogger(__name__)


def setup_logging(lang_src: str, lang_dst: str, file_mode: str = "a", folder: Path = Path("logs")) -> Path:
    log_dir = folder / lang_dst
    log_dir.mkdir(exist_ok=True, parents=True)
    log_file = log_dir / f"{lang_src}.log"

    # The converters set up the logging from their own threads: replacing the handler while another thread
    # writes with it would reopen its file, and leave it open.
    if file_mode == "a" and any(
        isinstance(handler, logging.FileHandler) and handler.baseFilename == os.path.abspath(log_file)
        for handler in logging.getLogger().handlers
    ):
        return log_file

    logging.basicConfig(
        datefmt="%Y-%m-%d %H:%M:%S",
        filename=log_file,
        filemode=file_mode,
        force=True,
        format="%(asctime)s %(levelname)s:%(name)s:%(process)d %(message)s",
        level=logging.INFO,
    )
    return log_file


def check_for_templates_status(templates_status: list[tuple[str, str]]) -> bool:
    skipped: set[str] = set()

    for word, status in templates_status:
        if status == "skipped" and word not in skipped:
            log.warning("Skipped: %r", word)
            skipped.add(word)

    return bool(skipped)


def convert_pronunciation(pronunciations: list[str]) -> str:
    """Return the HTML code to include for pronunciation(s) of a word."""
    return f" {' · '.join(pronunciations)}" if pronunciations else ""


def flatten(seq: list[str]) -> list[str]:
    """
    Flatten non-empty items from *seq*.

    >>> flatten(["a", ("b", "", "c"), ["d"]])
    ['a', 'b', 'c', 'd']
    """
    res: list[str] = []
    for item in seq:
        if isinstance(item, list | tuple):
            res.extend(sitem for sitem in item if sitem)
        elif item:
            res.append(item)
    return res


def unique(seq: list[str]) -> list[str]:
    """
    Return *seq* without duplicates.

    >>> unique(["foo", "foo"])
    ['foo']
    """
    res: list[str] = []
    for item in seq:
        if item not in res:
            res.append(item)
    return res


RE_WORD = re.compile(r'<span class="mw-page-title-main">([^<]+)</span>')


def get_random_word(locale: str) -> str:
    """Retrieve a random word."""
    url = lang.random_word_url[locale]

    while True:
        with constants.SESSION.get(url) as req:
            req.raise_for_status()
            if match := RE_WORD.search(req.text):
                word: str = match[1]
                if ":" not in word and "/" not in word:
                    log.info(f"Got random: {word!r}")
                    break
                log.info(f"Got {word=}, trying a new one instead ...")
            log.info("Got no match, trying again ...")

    if "CI" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "ab") as fh:
            fh.write(f"word={word}\n".encode())

    return word


def guess_lang_origin(locale: str) -> str:
    """
    Determine the lang origin from a locale.

    >>> guess_lang_origin("fr")
    'fr'
    >>> guess_lang_origin("fro")
    'fr'
    >>> guess_lang_origin("fr:it")
    'fr'
    >>> guess_lang_origin("it:fr")
    'it'
    """
    if ":" in locale:
        # `fr:fro` → source is FR
        return locale.lower().split(":", 1)[0]
    return constants.LOCALE_ORIGIN.get(locale, locale)


def guess_locales(locale: str, *, use_log: bool = True) -> tuple[str, str]:
    """
    >>> guess_locales("fr")
    ('fr', 'fr')
    >>> guess_locales("fro")
    ('fr', 'fro')
    >>> guess_locales("fr:fro")
    ('fr', 'fro')
    >>> guess_locales("fr:it")
    ('fr', 'it')
    >>> guess_locales("it:fr")
    ('it', 'fr')
    """
    if ":" in locale:
        # Example with "fr:fro" → source is FR, destination is FRO
        # because FRO is part of the FR Wiktionary
        lang_src, lang_dst = locale.split(":", 1)
    else:
        lang_src = lang_dst = locale

    lang_src = guess_lang_origin(lang_src)

    if use_log:
        log.info(
            "Determined source lang %r, and destination lang %r, from %s",
            lang_src,
            lang_dst,
            f"{locale=}",
        )

    return lang_src, lang_dst


@cache
def format_pos(locale: str, value: str) -> str:
    """Properly format the part of speech (POS).

    >>> format_pos("cs", "význam (1)")
    'Význam'

    >>> format_pos("da", "{{pers-pronom 1}}")
    'Pronomen'
    >>> format_pos("da", "formelt subjekt")
    'Formelt Subjekt'
    >>> format_pos("da", "verb")
    'Verbum'
    >>> format_pos("da", "verbum")
    'Verbum'

    >>> format_pos("de", "substantiv")
    'Substantiv'
    >>> format_pos("de", "substantiv/wortverbindung/redewendung")
    'Substantiv'

    >>> format_pos("el", "{{έκφραση|el}}")
    'Έκφραση'
    >>> format_pos("el", "έκφραση")
    'Έκφραση'

    >>> format_pos("en", "proper noun 1")
    'Proper Noun'
    >>> format_pos("en", "proper noun")
    'Proper Noun'
    >>> format_pos("en", "symbols")
    'Symbol'

    >>> format_pos("eo", "{{signifoj}}")
    'Signifo'
    >>> format_pos("eo", "{{vortospeco|adverbo, vortgrupo|eo}}")
    'Adverbo'
    >>> format_pos("eo", "signifo")
    'Signifo'

    >>> format_pos("es", "{{verbo transitivo|es|terciopersonal}}")
    'Verbo'
    >>> format_pos("es", "{{verbo|es|terciopersonal}}")
    'Verbo'
    >>> format_pos("es", "verbo transitivo")
    'Verbo'
    >>> format_pos("es", "verbo")
    'Verbo'

    >>> format_pos("fi", "substantiivit")
    'Substantiivi'
    >>> format_pos("fi", "verbit")
    'Verbi'

    >>> format_pos("fr", "{{s|lettre|fr}}")
    'Lettre'
    >>> format_pos("fr", "adjectif démonstratif")
    'Adjectif'
    >>> format_pos("fr", "lettre")
    'Lettre'

    >>> format_pos("it", "{{loc nom}}")
    'Locuzione Nominale'
    >>> format_pos("it", "{{nome}}")
    'Nome'
    >>> format_pos("it", "nome")
    'Nome'

    >>> format_pos("ja", "{{noun|ja}}")
    '名詞'
    >>> format_pos("ja", "{{prov|jpn}}")
    '熟語'
    >>> format_pos("ja", "{{adjective}}")
    '形容詞'
    >>> format_pos("ja", "{{verb}}（中国地方）")
    '動詞'
    >>> format_pos("ja", "動詞 見てる・縮約形")
    '動詞'
    >>> format_pos("ja", "副詞1")
    '副詞'
    >>> format_pos("ja", "助詞（[[漢文]]）")
    '助詞'
    >>> format_pos("ja", "名詞: 将棋の駒 • Abbr")
    '名詞'
    >>> format_pos("ja", "名詞：ダブリュー")
    '名詞'
    >>> format_pos("ja", "名詞・サ変動詞")
    '名詞'
    >>> format_pos("ja", "名詞･田の実")
    '名詞'

    >>> format_pos("jbo", "cmavo")
    'cmavo'

    >>> format_pos("ko", "동사 8")
    '동사'
    >>> format_pos("ko", "명사 10")
    '명사'

    >>> format_pos("la", "{{int:wikt-verbum-tr}}")
    'Verbum Transitivum'

    >>> format_pos("lt", "daiktavardis #1")
    'Daiktavardis'

    >>> format_pos("nl", "{{noun|nld}}")
    'Zelfstandig Naamwoord'
    >>> format_pos("nl", "interj2")
    'Tussenwerpsel'
    >>> format_pos("nl", "pronom-pos")
    'Voornaamwoord'

    >>> format_pos("no", "verb 1")
    'Verb'
    >>> format_pos("no", "egennavn, toponym")
    'Egennavn'
    >>> format_pos("no", "verb")
    'Verb'

    >>> format_pos("pl", "czasownik, forma fleksyjna")
    'Czasownik'
    >>> format_pos("pl", "czasownik przechodni dokonany")
    'Czasownik'
    >>> format_pos("pl", "przymiotnik jakościowy")
    'Przymiotnik'

    >>> format_pos("pt", "{{pepb|sinónimo")
    'Sinónimo'
    >>> format_pos("pt", "{{pepb|acrónimo|acrônimo|inline=1")
    'Acrónimo'
    >>> format_pos("pt", "substantivo1")
    'Substantivo'
    >>> format_pos("pt", "substantivo 1")
    'Substantivo'
    >>> format_pos("pt", "substantivo²")
    'Substantivo'
    >>> format_pos("pt", "Substantivo")
    'Substantivo'
    >>> format_pos("pt", "substantivo <small>''Feminino''</small>")
    'Substantivo'
    >>> format_pos("pt", "{{locução substantiva|pt}}<sup><small>2</small></sup>")
    'Locução'
    >>> format_pos("pt", "pronome pessoal")
    'Pronome'
    >>> format_pos("pt", "verbo")
    'Verbo'
    >>> format_pos("pt", "verbos derivados")
    'Verbo'

    >>> format_pos("ro", "{{verb auxiliar}}")
    'Verb'
    >>> format_pos("ro", "verb")
    'Verb'

    >>> format_pos("th", "คำนาม 1")
    'คำนาม'

    >>> format_pos("tr", "ad 2")
    'Ad'
    >>> format_pos("tr", "eylem oranlı")
    'Eylem'

    >>> format_pos("zh", "發音 1")
    '發音'
    >>> format_pos("zh", "發音1")
    '發音'
    >>> format_pos("zh", "讀音①")
    '讀音'
    """
    for pattern in part_of_speech.PATTERNS.get(locale, []):
        value = pattern(r"\1", value)
    value = part_of_speech.MERGE.get(locale, {}).get(value, value).strip()
    return value if locale == "jbo" else value.title()


@cache
def is_cyrillic(char: str) -> bool:
    return (
        "\u0400" <= char <= "\u04ff"  # Cyrillic
        or "\u0500" <= char <= "\u052f"  # Cyrillic Supplement
        or "\u2de0" <= char <= "\u2dff"  # Cyrillic Extended-A
        or "\ua640" <= char <= "\ua69f"  # Cyrillic Extended-B
        or "\u1c80" <= char <= "\u1c8f"  # Cyrillic Extended-C
    )


@cache
def is_japanese_kana(char: str) -> bool:
    # hiragana is U+3040 - U+309F, katakana is U+30A0 - U+30FF
    return "\u3040" <= char <= "\u30ff"


@cache
def to_katakana(text: str) -> str:
    return jaconv.hira2kata(text)


@cache
def is_japanese_or_chinese(char: str) -> bool:
    return (
        "\u30ff" <= char <= "\u4dbf"  # Japanese
        or "\u4e00" <= char <= "\u9fff"  # Chinese
    )


@cache
def guess_prefix(word: str, *, locale: str = "") -> str:
    """Determine the word prefix for the given *word*.

    Inspiration: me ᕦ(ò_óˇ)ᕤ  <-- aka BoboTiG ^^
    Inspiration: https://pgaskin.net/dictutil/dicthtml/prefixes.html
    Inspiration: https://github.com/pettarin/penelope/blob/v3.1.3/penelope/prefix_kobo.py#L16
    Inspiration: https://github.com/cessen/kobo_jp_dict/blob/2f14c08dbd6e5dfb7f3bc95bace6ecead3a8ddb5/src/kobo.rs#L183 (for Japanese support)

    Converted from https://github.com/pgaskin/dictutil/blob/v0.3.2/kobodict/util.go#L44.

    Note: for words like "°GL", the Kobo will first check "11.html" and then "gl.html",
          so to speed-up the lookup, let's store such words into "11.html".

    Here are some debug logs to help understand what Kobo does:

        (dictionary.debug) got alternative search terms: "°GL", "°gl", "GL" for word "°GL"
        (ui.debug) static QByteArray Unzipper::extractFile() "/mnt/onboard/.kobo/dict/dicthtml-fr.zip", "11.html")

        (dictionary.debug) got alternative search terms: "X temps", "x temps", "X TEMPS", "Xtemps" for word "X temps"
        (ui.debug) static QByteArray Unzipper::extractFile("/mnt/onboard/.kobo/dict/dicthtml-fr.zip", "xa.html")

        (dictionary.debug) got alternative search terms: "A/cm2", "a/cm2", "A/CM2", "Acm2" for word "A/cm2"
        (ui.debug) static QByteArray Unzipper::extractFile("/mnt/onboard/.kobo/dict/dicthtml-fr.zip", "11.html")

        (dictionary.debug) got alternative search terms: ".vi", ".VI", "vi" for word ".vi"
        (ui.debug) static QByteArray Unzipper::extractFile("/mnt/onboard/.kobo/dict/dicthtml-fr.zip", "11.html")

        (dictionary.debug) HtmlForJapanese:  "レ"  (originally:  "レ" ) => prefix:  "レ"
        (dictionary.debug) HtmlForJapanese:  "レ"  => In prefix file:  "レ"
        (dictionary.debug) SearchForJapaneseWordInHtml: => index:  "レ" Regex:  "(<a name="レ" />.*</w>)"
        (dictionary.debug) got alternative search terms:  ("レ")  for word:  "レ"
        (dictionary.debug) SearchForJapaneseWordInHtml: => index:  "レ" Regex:  "(<a name="レ" />.*</w>)"

        (dictionary.debug) HtmlForJapanese:  "レイモン"  (originally:  "レイモン" ) => prefix:  "レイ"
        (dictionary.debug) HtmlForJapanese:  "レイモン"  => In prefix file:  "レイ"
        (dictionary.debug) SearchForJapaneseWordInHtml: => index:  "レイモン" Regex:  "(<a name="レイモン" />.*</w>)"
        (dictionary.debug) got alternative search terms:  ("レイモン")  for word:  "レイモン"
        (dictionary.debug) SearchForJapaneseWordInHtml: => index:  "レイプ" Regex:  "(<a name="レイプ" />.*</w>)

        (dictionary.debug) HtmlForJapanese:  "ハ"  (originally:  "は" ) => prefix:  "ハ"
        (dictionary.debug) HtmlForJapanese:  "は"  => In prefix file:  "ハ"
        (dictionary.debug) SearchForJapaneseWordInHtml: => index:  "ハ" Regex:  "(<a name="ハ" />.*</w>)"

        >>> guess_prefix("test")
        'te'
        >>> guess_prefix("a-")
        '11'
        >>> guess_prefix("-an")
        '11'
        >>> guess_prefix("GB")
        'gb'
        >>> guess_prefix("a")
        'aa'
        >>> guess_prefix("aa")
        'aa'
        >>> guess_prefix("aaa")
        'aa'
        >>> guess_prefix("Èe")
        'èe'
        >>> guess_prefix("Ȅe")
        'ȅe'
        >>> guess_prefix("eȄ")
        'eȅ'
        >>> guess_prefix("Ȅ!")
        '11'
        >>> guess_prefix("ébahir")
        'éb'
        >>> guess_prefix("kébab")
        'ké'
        >>> guess_prefix("aérer")
        'aé'
        >>> guess_prefix("living-room")
        'li'
        >>> guess_prefix("multiple words")
        'mu'
        >>> guess_prefix("àççèñts")
        'àç'
        >>> guess_prefix("à")
        'àa'
        >>> guess_prefix("a1")
        '11'
        >>> guess_prefix("ô")
        'ôa'
        >>> guess_prefix("ç")
        'ça'
        >>> guess_prefix("")
        '11'
        >>> guess_prefix(" ")
        '11'
        >>> guess_prefix(" x")
        'xa'
        >>> guess_prefix("x ")
        'xa'
        >>> guess_prefix(" xx")
        'xa'
        >>> guess_prefix(" ")
        '11'
        >>> guess_prefix("  ")
        '11'
        >>> guess_prefix("   ")
        '11'
        >>> guess_prefix("\t\t")
        '11'
        >>> guess_prefix("\t\t\t")
        '11'
        >>> guess_prefix("  x")
        '11'
        >>> guess_prefix("  xy")
        '11'
        >>> guess_prefix("  xyz")
        '11'
        >>> guess_prefix("x z")
        'xa'
        >>> guess_prefix(" 123")
        '11'
        >>> guess_prefix("42")
        '11'
        >>> guess_prefix("x 23")
        'xa'
        >>> guess_prefix("д")
        'д'
        >>> guess_prefix(" д")
        'д'
        >>> guess_prefix("д ")
        'д'
        >>> guess_prefix(" дд")
        'д'
        >>> guess_prefix("aд")
        'aд'
        >>> guess_prefix("дa")
        'дa'
        >>> guess_prefix("aдa")
        'aд'
        >>> guess_prefix("дaд")
        'дa'
        >>> guess_prefix("未未")
        '未未'
        >>> guess_prefix("未")
        '未a'
        >>> guess_prefix("  未")
        '11'
        >>> guess_prefix(" 未")
        '未a'
        >>> guess_prefix("x未")
        'x未'
        >>> guess_prefix("未x")
        '未x'
        >>> guess_prefix("xy未")
        'xy'
        >>> guess_prefix("还没")
        '还没'
        >>> guess_prefix(".vi")
        '11'
        >>> guess_prefix("/aba")
        '11'
        >>> guess_prefix("a/b")
        '11'
        >>> guess_prefix("’alif")
        '11'
        >>> guess_prefix("°GL")
        '11'
        >>> guess_prefix("وهيبة")
        'وه'
        >>> guess_prefix("!")
        '11'
        >>> guess_prefix("!!")
        '11'
        >>> guess_prefix("!!!")
        '11'
        >>> guess_prefix("x!")
        '11'
        >>> guess_prefix("x!!")
        '11'
        >>> guess_prefix("xx!")
        'xx'
        >>> guess_prefix("xxx!")
        'xx'
        >>> guess_prefix("  !")
        '11'
        >>> guess_prefix(" !!")
        '11'
        >>> guess_prefix(" !!!")
        '11'
        >>> guess_prefix(" !")
        '11'
        >>> guess_prefix("  !!")
        '11'
        >>> guess_prefix("   !!!")
        '11'
        >>> guess_prefix(" x!")
        'xa'
        >>> guess_prefix(" x!!")
        'xa'
        >>> guess_prefix(" xx!")
        'xa'
        >>> guess_prefix(" xxx!")
        'xa'
        >>> guess_prefix("x\\x00y")
        'xa'
        >>> guess_prefix("\\x00xy")
        '11'

        Past problematic cases:

        >>> guess_prefix("İslahiye")
        'is'
        >>> guess_prefix("б/а")
        ''
        >>> guess_prefix("б-p")
        'б-'

        # Japanese from non-Japaense dictionary:

        >>> guess_prefix("阪")
        '阪a'
        >>> guess_prefix("大阪")
        '大阪'
        >>> guess_prefix("長すぎる")
        '長す'
        >>> guess_prefix("の人気が高いことはもちろん若い女性からも「")
        'の人'
        >>> guess_prefix(" 】")
        '11'
        >>> guess_prefix("あ")
        'あa'
        >>> guess_prefix("あかつき")
        'あか'
        >>> guess_prefix("は")
        'はa'
        >>> guess_prefix("ア")
        'アa'
        >>> guess_prefix("アカツキ")
        'アカ'
        >>> guess_prefix("日")
        '日a'
        >>> guess_prefix("日大本")
        '日大'

        #
        # Cases for Japanese dictionary.
        #

        # Chinese:

        >>> guess_prefix("未未", locale="ja")
        '未'
        >>> guess_prefix("未", locale="ja")
        '未'
        >>> guess_prefix("  未", locale="ja")
        '11'
        >>> guess_prefix(" 未", locale="ja")
        '未'
        >>> guess_prefix("x未", locale="ja")
        'x未'
        >>> guess_prefix("未x", locale="ja")
        '未'
        >>> guess_prefix("还没", locale="ja")
        '还'

        # Japanese:

        >>> guess_prefix("阪", locale="ja")
        '阪'
        >>> guess_prefix("大阪", locale="ja")
        '大'
        >>> guess_prefix("長すぎる", locale="ja")
        '長'
        >>> guess_prefix("の人気が高いことはもちろん若い女性からも「", locale="ja")
        'ノ人'
        >>> guess_prefix(" 】", locale="ja")
        '11'
        >>> guess_prefix("あ", locale="ja")
        'ア'
        >>> guess_prefix("あかつき", locale="ja")
        'アカ'
        >>> guess_prefix("は", locale="ja")
        'ハ'
        >>> guess_prefix("ア", locale="ja")
        'ア'
        >>> guess_prefix("アカツキ", locale="ja")
        'アカ'
        >>> guess_prefix("日", locale="ja")
        '日'
        >>> guess_prefix("日大本", locale="ja")
        '日'
    """
    if "\x00" in (prefix := word):
        prefix = prefix.split("\x00", 1)[0]

    if len(prefix) > 2:
        prefix = prefix[:2]
    prefix = prefix.strip()

    # Special lowercasing: handle Turkish 'İ' (U+0130) to 'i'.
    # Turkish 'İ' (U+0130) lowercases to 'i̇' (i + combining dot above), but Kobo and Go convert it to 'i'.
    # So we manually convert 'İ' to 'i'.
    if not (prefix := "".join("i" if char == "\u0130" else char.lower() for char in prefix)):
        return "11"

    if is_cyrillic(prefix[0]):
        return "" if prefix[-1] == "/" else prefix

    if locale == "ja":
        if is_japanese_kana(prefix[0]):
            return to_katakana(prefix)

        if is_japanese_or_chinese(prefix[0]):
            return prefix[0]

    if len(prefix) < 2:
        prefix += "a"

    return prefix if prefix.isalpha() else "11"


_RE_FORMULAS = re.compile(r"<(chem|hiero|math)>[\s\S]*?</\1>")


def save_formulas(text: str) -> tuple[dict[str, str], str]:
    """Save <chem>, <hiero>, and <math> parts to prevent altering them."""
    if not text:
        return {}, ""

    formulas: dict[str, str] = {}

    def _replace_formula(match: re.Match[str]) -> str:
        rpl = f"##{match[1]}{len(formulas)}##"
        formulas[rpl] = match[0]
        return rpl

    text = _RE_FORMULAS.sub(_replace_formula, text)
    return formulas, text


def restore_formulas(formulas: dict[str, str], text: str) -> str:
    """Restore <chem>, <hiero>, and <math>, parts."""
    if not formulas or not text:
        return text

    for rpl, formula in formulas.items():
        text = text.replace(rpl, formula)

    return text


# Explicit closing tags with possessive quantifiers avoid character-by-character backtracking
_RE_MATH_ATTRS = re.compile(r"<math\s+[^>]+>+((?:(?!</math>).)+?)</math>")
_RE_NOWIKI = re.compile(r"(<nowiki>(?:(?!</nowiki>).)+?</nowiki>)")
_RE_NOINCLUDE = re.compile(r"<noinclude>([^<]++)</noinclude>")
_RE_GALLERY = re.compile(r"(?s)<gallery>((?:(?!</gallery>).)*?)</gallery>")

# Non-capturing inner group avoids repeated backtracking across <br> tags
_RE_BR_CONSECUTIVE = re.compile(r"((?:<br\b[^>]*/?>)++)")

# Prevent backtracking on Arabic/Persian characters by separating the non-Arabic/non-'<' prefix
_RE_ARABIC_PERSIAN = re.compile(r"<i>([^<\u0627-\u064a]*+[\u0627-\u064a]++[^<]*+)</i>")

# Wikitext bold and italic formatting using `regex` atomic and possessive groups
_REGEX_BOLD = regex.compile(r"'''(\0*+[^'\n]++(?>[^']++|\'(?!''))*+)'''")
_REGEX_ITALIC = regex.compile(r"''(\0*+[^'\n]++(?>[^']++|\'(?!'))*+)''(?!')")
# Crossed tags, when only the start, or the end, of a bold text is in italic
_RE_CROSSED_START = re.compile(r"<i><b>([^<]*+)</i>")
_RE_CROSSED_END = re.compile(r"<i>([^<]*+)</b></i>")

# Links
_RE_LINK_LOCAL = re.compile(r"\[\[([^|:\]]++)\]\]")
_RE_LINK_TEMPLATE = re.compile(r"\[\[(\{\{[^}]++\}\})\]\]")
_RE_LINK_PIPE = re.compile(r"\[\[[^|\]]++\|((?:[^\]]++|\](?!\]))*+)\]\]")
_RE_EXT_LINK_DBL = re.compile(r"\[\[https?://[^\s]++\s[^\]]++\]\]")
_RE_EXT_LINK_NO_TEXT = re.compile(r"\[https?://[^\s\]]++\]")
_RE_EXT_LINK_TEXT = re.compile(r"\[https?://[^\s]++\s([^\]]++)\]")
_RE_EXT_LINK_SCHEMALESS = re.compile(r"\[//[^\s]++\s([^\]]++)\]")

# MediaWiki structures
_RE_TABLE = re.compile(r"{\|(?:[^|}]++|\|(?!\}))*+\|}")
_RE_HEADING = re.compile(r"(?m)^=+\s?+([^=]++)\s?=+")
_RE_LIST_ITEM = re.compile(r"(?m)^\*+\s?+")
_RE_MAGIC_WORDS = re.compile(r"__[A-Z]++__")
_RE_EMPTY_TAGS = re.compile(r"<([^>]++)>[? ]*+</\1>")
_RE_MULTIPLE_SPACES = re.compile(r"[^\S\n]{2,}+")
_RE_SPACE_BEFORE_DOT = re.compile(r"[^\S\n]++\.")
_RE_ANGLE_BRACKETS_SINGLE = re.compile(r"<<([^/>]++)>>")

# Special characters and entities
_RE_LT_SPACE = re.compile(r'<[ ]++(?!\\")')
# Tags, and inline modifiers, can have spaces before the closing bracket: <ruby >, <t:cookie >
_RE_GT_SPACE = re.compile(r'(<(?:\w++:(?!\s)[^<>]*+|/?+\w++(?:\s++[\w:-]++=[^<>]*+)?+\s*+)>)|(?<!")[ ]++>')
_RE_ESCAPED_LT_DIGIT = re.compile(r"(?<!=)<(\d)")
_RE_HTML_ENTITIES = re.compile(r"&([A-Za-z][A-Za-z0-9]*+;)")
_RE_HTML_DIV_P = re.compile(r"</?(?:div|p)\b[^>]*+>")


def clean(text: str) -> str:
    r"""Cleans up the provided Wikicode.
    Removes templates, tables, parser hooks, magic words, HTML tags and file embeds.
    Keeps links.
    Source: https://github.com/macbre/mediawiki-dump/blob/3f1553a/mediawiki_dump/tokenizer.py#L8

        >>> clean("[[{{lc:{{gul}}}}]] ''{{l|gul|moco}}'' [[{{lc:{{ff}}}}]]")
        '{{lc:{{gul}}}} <i>{{l|gul|moco}}</i> {{lc:{{ff}}}}'

        >>> clean(":*<b>Sinónimo:</b> irascibilidad.")  # iracundia
        '<b>Sinónimo:</b> irascibilidad.'
        >>> clean(":*<b>Sinónimos:</b> irascibilidad.")  # iracundia
        '<b>Sinónimos:</b> irascibilidad.'

        >>> clean(r"<math>x \in ]x_0 - \epsilon, x_0[</math> och <math>f(x) > f(x_0)</math> för alla <math>x \in ]x_0, x_0 + \epsilon[</math>")
        '<math>x \\in ]x_0 - \\epsilon, x_0[</math> och <math>f(x) > f(x_0)</math> för alla <math>x \\in ]x_0, x_0 + \\epsilon[</math>'
        >>> clean(r'<math style="vertical-align:+0%;">x \in ]x_0 - \epsilon, x_0[</math>')
        '<math>x \\in ]x_0 - \\epsilon, x_0[</math>'
        >>> clean(r"<math> \epsilon > 0 <2</math>")
        '<math> \\epsilon > 0 <2</math>'
        >>> clean(r"<math> d(x_k, x_m) < \epsilon </math>")
        '<math> d(x_k, x_m) < \\epsilon </math>'

        >>> clean("{{Lien web|url=http://stella.atilf.fr/few/|titre=Französisches Etymologisches Wörterbuch}}")
        '{{Lien web|url=http://stella.atilf.fr/few/|titre=Französisches Etymologisches Wörterbuch}}'

        >>> clean("")
        ''
        >>> clean("<span style='color:black'>[[♣]]</span>")
        "<span style='color:black'>♣</span>"
        >>> clean("''italic''")
        '<i>italic</i>'
        >>> clean("'''strong'''")
        '<b>strong</b>'
        >>> clean("''italic and '''strong'''''")
        '<i>italic and <b>strong</b></i>'
        >>> clean("'''strong and ''italic'''''")
        '<b>strong and <i>italic</i></b>'
        >>> clean("'''''italic'' and strong'''")
        '<b><i>italic</i> and strong</b>'
        >>> clean("'''''Parer à'''''")
        '<i><b>Parer à</b></i>'
        >>> clean("''Contraction de [[préposition]] ''[[à]]'' et de l'[[article]]    défini ''[[les]]'' .''")
        "<i>Contraction de préposition </i>à<i> et de l'article défini </i>les<i>.</i>"
        >>> clean("'''Contraction de [[préposition]] '''[[à]]''' et de l'[[article]] défini '''[[les]]''' .'''")
        "<b>Contraction de préposition </b>à<b> et de l'article défini </b>les<b>.</b>"
        >>> clean("общественные\xa0 бани\xa0.")  # термы
        'общественные бани.'

        >>> clean("[[{{nom langue|gcr}}]]")
        '{{nom langue|gcr}}'
        >>> clean("[[a|b]]")
        'b'
        >>> clean("[[-au|-[e]au]]")
        '-[e]au'
        >>> clean("[[Stó:lō]]")
        'Stó:lō'
        >>> clean("[[Annexe:Principales puissances de 10|10{{e|&minus;6}}]] [[gray#fr-nom|gray]]")
        '10{{e|−6}} gray'

        >>> clean("[http://www.bertrange.fr/bienvenue/historique/]")
        ''
        >>> clean("[https://fr.wikipedia.org/wiki/Gerardus_Johannes_Mulder Gerardus Johannes Mulder]")
        'Gerardus Johannes Mulder'
        >>> clean("[//www.nps.gov/ande/historyculture/myth-shebang.htm the US National Park Service]")
        'the US National Park Service'
        >>> clean("<sup>[http://www.iupac.org/6612x2419.pdf]</sup> à la [[place]] en 1997<sup>[http://www.iupac.org/6912x2471.pdf]</sup>")
        'à la place en 1997'
        >>> clean("[[http://www.tv5monde.com/cms/chaine-francophone/lf/Merci-Professeur/p-17081-Une-peur-bleue.htm?episode=10 Voir aussi l’explication de Bernard Cerquiglini en images]]")
        ''

        >>> clean("<nowiki/>")
        ''
        >>> clean("<nowiki>«</nowiki>")
        '«'
        >>> clean("<nowiki>''</nowiki> <nowiki>''</nowiki>")
        "'' ''"
        >>> clean("<noinclude>{{字源|拳}}</noinclude>")
        ''
        >>> clean("foo|anticuado por [[cerrojo]] e influido por [[fierro]] [http://books.google.es/books?id=or7_PqeALCMC&pg=PA21&dq=%22ferrojo%22]|yeah")
        'foo|anticuado por cerrojo e influido por fierro |yeah'
        >>> clean("<<country>>")
        'country'
        >>> clean("<<region/Middle East>>")
        '<<region/Middle East>>'

        >>> clean("{|foo..|}")
        ''

        >>> clean("{{гл ru 11b/c''-ся\n|основа=в\n|слоги={{по-слогам|ви́|ться}}\n}}")
        '{{гл ru 11b/c-ся|основа=в|слоги={{по-слогам|ви́|ться}}}}'

        >>> clean("__NOTOC__")
        ''
        >>> clean("A_____B, B_____A")
        'A_____B, B_____A'

        >>> clean("<gallery>\nImage: Hydra (creature).jpg|due idre minacciose\nImage: Hydre.jpg|idra minacciosa\nImage: Chateauneuf-Randon de Joyeuse.svg|d'oro, a tre pali d'azzurro; al capo di rosso caricato di tre idre minacciose del campo<br /></gallery>")
        ''

        >>> clean("<br/>")
        '<br/>'
        >>> clean("<br>")
        '<br/>'
        >>> clean("<br/><br /><br>")
        '<br/>'
        >>> clean("{{code|html|<br />}}")
        '{{code|html|<br/>}}'
        >>> clean("{{code|js|<br />}}")
        '{{code|js|<br/>}}'

        >>> clean(" <")
        '<'
        >>> clean('<\\"')
        '<\\"'
        >>> clean('< \\"')
        '< \\"'
        >>> clean("< ")
        '&lt;'
        >>> clean(" < ")
        '&lt;'
        >>> clean(" >")
        '&gt;'
        >>> clean("> ")
        '>'
        >>> clean(" > ")
        '&gt;'
        >>> clean("{{affix|hu|sütemény<t:cookie >|forma<t:mould>}} > a")
        '{{affix|hu|sütemény<t:cookie >|forma<t:mould>}} &gt; a'
        >>> clean("<ruby ><rb>a</rb></ruby > > b")
        '<ruby ><rb>a</rb></ruby > &gt; b'
        >>> clean("<lat. a > b")
        '<lat. a &gt; b'
        >>> clean('\\">')
        '\\">'
        >>> clean('\\" >')
        '\\" >'

        >>> clean("<sup></sup>")
        ''
        >>> clean("<sup>?</sup>")
        ''
        >>> clean("<i> </i>")
        ''

        >>> clean('(1973) :<div lang="en" style="font-style:italic">\n::Bad Leroy Brown</div>')
        '(1973) :::Bad Leroy Brown'

        >>> clean("(CMI90<0,05 μg/ml)")
        '(CMI90&lt;0,05 μg/ml)'
        >>> clean("<i>(<1971)</i>")
        '<i>(&lt;1971)</i>'
        >>> clean("=<2010")
        '=<2010'
    """

    # Speed-up lookup

    # <math style="bla" foo=bar>formula</math> → <math>formula</math>
    text = _RE_MATH_ATTRS.sub(r"<math>\1</math>", text)

    formulas, text = save_formulas(text)

    # Save <nowiki> parts to prevent altering them
    if nowikis := _RE_NOWIKI.findall(text):
        for idx, nowiki in enumerate(nowikis):
            text = text.replace(nowiki, f"##nowiki{idx}##")

    # <nowiki/> → ''
    text = text.replace("<nowiki/>", "")

    # Remove line breaks
    text = text.replace("\n", "")

    # HTML
    # Source: https://github.com/5j9/wikitextparser/blob/b24033b/wikitextparser/_wikitext.py#L83
    text = _REGEX_BOLD.sub(r"<b>\1</b>", text)
    # ''foo'' → <i>foo></i>
    text = _REGEX_ITALIC.sub(r"<i>\1</i>", text)
    # <i><b>foo</i> bar</b> → <b><i>foo</i> bar</b>
    text = _RE_CROSSED_START.sub(r"<b><i>\1</i>", text)
    # <b>foo <i>bar</b></i> → <b>foo <i>bar</i></b>
    text = _RE_CROSSED_END.sub(r"<i>\1</i></b>", text)

    # Consecutive <br> → '<br/>'
    text = _RE_BR_CONSECUTIVE.sub("<br/>", text)

    # <noinclude>»</noinclude> → ''
    text = _RE_NOINCLUDE.sub("", text)

    # <gallery>
    text = _RE_GALLERY.sub("", text)

    # Local links
    # [[a]] → a
    text = _RE_LINK_LOCAL.sub(r"\1", text)

    # Links
    # Internal: [[{{a|b}}]] → {{a|b}}
    text = _RE_LINK_TEMPLATE.sub(r"\1", text)
    # Internal: [[a|b]] → b
    text = _RE_LINK_PIPE.sub(r"\1", text)
    # External: [[http://example.com Some text]] → ''
    text = _RE_EXT_LINK_DBL.sub("", text)
    # External: [http://example.com] → ''
    text = _RE_EXT_LINK_NO_TEXT.sub("", text)
    # External: [http://example.com Some text] → 'Some text'
    text = _RE_EXT_LINK_TEXT.sub(r"\1", text)
    # External: [//example.com Some text] → 'Some text'
    text = _RE_EXT_LINK_SCHEMALESS.sub(r"\1", text)
    text = text.replace("[[", "").replace("]]", "")

    # Tables
    # {|foo..|}
    text = _RE_TABLE.sub("", text)

    # Headings
    # == a == → a
    # text = _RE_HEADING.sub(lambda m: m.group(1).strip(), text)

    # Lists
    # text = _RE_LIST_ITEM.sub("", text)

    # Magic words
    # __TOC__
    text = _RE_MAGIC_WORDS.sub("", text)

    # Remove extra quotes, and brackets, left
    text = text.replace("''", "").replace(" []", "").replace(" ]", "")

    # Remove empty HTML tags
    # <sup></sup> → ''
    # <sup>?</sup> → ''
    # <i> </i> → ''
    text = _RE_EMPTY_TAGS.sub("", text)

    # Remove extra spaces
    text = _RE_MULTIPLE_SPACES.sub(" ", text)
    text = _RE_SPACE_BEFORE_DOT.sub(".", text)

    # <<bar>> → foo
    text = _RE_ANGLE_BRACKETS_SINGLE.sub(r"\1", text)
    # <<foo/bar>> → bar
    # text = sub(r"<<(?:[^/>]+)/([^>]+)>>", r"\1", text)

    # Convert single "< ", and " >" to HTML quotes
    text = _RE_LT_SPACE.sub("&lt; ", text)
    if " >" in text:
        text = _RE_GT_SPACE.sub(lambda m: m[1] or " &gt;", text)

    # Escape "<N" but not "{{tpl|...|arg=<N}}"
    text = _RE_ESCAPED_LT_DIGIT.sub(r"&lt;\1", text)

    # Replace HTML entities
    if "&" in text:
        text = _RE_HTML_ENTITIES.sub(lambda m: constants.HTML_ENTITIES.get(m[1], f"&{m[1]}"), text)

    text = restore_formulas(formulas, text)

    # Restore nowiki parts
    for idx, nowiki in enumerate(nowikis):
        text = text.replace(f"##nowiki{idx}##", nowiki[8:-9])

    # Remove those HTML tags
    text = _RE_HTML_DIV_P.sub("", text)

    # ES - clean-up synonyms
    if ":*<b>Sinónimo" in text:
        text = text.replace(":*<b>Sinónimo", "<b>Sinónimo")
    # ES - clean-up usage
    if ":*<b>Uso" in text:
        text = text.replace(":*<b>Uso", "<b>Uso")

    return text.strip()


def render_formula(formula: str) -> str:
    """
    Convert a mathematic formula to a SVG string.

    Sizes are in `em`, so the formula follows the size of the text around it.
    """
    math = ziamath.Latex(formula, size=FORMULA_SIZE, color="currentColor")
    width, height = math.getsize()
    root = math.svgxml()
    root.set("width", f"{width / FORMULA_SIZE:.3f}em")
    root.set("height", f"{height / FORMULA_SIZE:.3f}em")
    root.set("style", f"vertical-align: {math.getyofst() / FORMULA_SIZE:.3f}em")
    return ElementTree.tostring(root, encoding="unicode")


def chem_to_tex(formula: str) -> str:
    r"""
    Convert a chemical formula in the mhchem syntax to TeX, ziamath has no mhchem support.

    Only the plain formulas: molecules, charges, bonds, hydrates, plus signs and arrows.

    >>> chem_to_tex("(CH3)2SO")
    '(\\mathrm{CH}_{3})_{2}\\mathrm{SO}'
    >>> chem_to_tex("SO4^2-")
    '\\mathrm{SO}_{4}^{2-}'
    >>> chem_to_tex("Na2CO3.10H2O")
    '\\mathrm{Na}_{2}\\mathrm{CO}_{3} \\cdot 10\\,\\mathrm{H}_{2}\\mathrm{O}'
    >>> chem_to_tex("2H2 + O2 -> 2H2O")
    '2\\,\\mathrm{H}_{2} + \\mathrm{O}_{2} \\longrightarrow 2\\,\\mathrm{H}_{2}\\mathrm{O}'
    >>> chem_to_tex("(Na,Ca)(Al,Fe,Li)(Al,Mg,Mn)6(BO3)3(Si6O18)(OH,F)4")
    '(\\mathrm{Na}{,}\\,\\mathrm{Ca})(\\mathrm{Al}{,}\\,\\mathrm{Fe}{,}\\,\\mathrm{Li})(\\mathrm{Al}{,}\\,\\mathrm{Mg}{,}\\,\\mathrm{Mn})_{6}(\\mathrm{BO}_{3})_{3}(\\mathrm{Si}_{6}\\mathrm{O}_{18})(\\mathrm{OH}{,}\\,\\mathrm{F})_{4}'
    >>> chem_to_tex("C_nH_{2n+2}")
    '\\mathrm{C}_{n}\\mathrm{H}_{2n+2}'
    >>> chem_to_tex("R-O-R'")
    '\\mathrm{R}{-}\\mathrm{O}{-}\\mathrm{R}^{\\prime}'
    >>> chem_to_tex("-N=N{-}")
    '{-}\\mathrm{N}{=}\\mathrm{N}\\text{-}'
    >>> chem_to_tex("-N#N{-}")
    '{-}\\mathrm{N}{\\equiv}\\mathrm{N}\\text{-}'
    >>> chem_to_tex(">C=O")
    '{>}\\mathrm{C}{=}\\mathrm{O}'
    >>> chem_to_tex("Ca2Al3[O|OHSiO4|Si2O7]")
    '\\mathrm{Ca}_{2}\\mathrm{Al}_{3}[\\mathrm{O}|\\mathrm{OHSiO}_{4}|\\mathrm{Si}_{2}\\mathrm{O}_{7}]'
    >>> chem_to_tex(r"SiO_2 \cdot \mathit n H_2O")
    '\\mathrm{SiO}_{2} \\cdot \\mathit n\\,\\mathrm{H}_{2}\\mathrm{O}'
    >>> chem_to_tex("CO2 <=> CO")
    Traceback (most recent call last):
    ...
    ValueError: Unsupported chemical formula 'CO2 <=> CO'
    >>> chem_to_tex("R-N+#NX-")
    Traceback (most recent call last):
    ...
    ValueError: Unsupported chemical formula 'R-N+#NX-'
    """
    tex = ""
    prev = ""
    pos = 0
    for match in CHEM_TOKEN.finditer(formula):
        if match.start() != pos:
            break
        pos = match.end()
        kind = match.lastgroup or ""
        text = match[0]
        if kind == "arrow":
            tex += r" \longrightarrow "
        elif kind == "plus":
            tex += " + "
        elif kind == "dot":
            tex += r" \cdot "
        elif kind == "letters":
            tex += rf"\mathrm{{{text}}}"
        elif kind == "digits":
            tex += rf"{text}\," if prev in CHEM_COEFFICIENT_AFTER else f"_{{{text}}}"
        elif kind == "charge":
            tex += f"^{{{text.strip('^{}')}}}"
        elif kind == "bond":
            tex += CHEM_BONDS[text]
        elif kind == "comma":
            tex += r"{,}\,"
        elif kind == "subscript":
            tex += f"_{{{text[1:].strip('{}')}}}"
        elif kind == "prime":
            tex += "^{" + r"\prime" * len(text) + "}"
        elif kind == "escaped":
            tex += rf"\text{{{text[1:-1]}}}"
        elif kind == "space":
            # A styled coefficient (\mathit n) is followed by a thin space, as in mhchem
            tex += r"\," if prev == "styled" else " "
        else:  # bracket, styled, command
            tex += text
        prev = kind
    if pos != len(formula):
        raise ValueError(f"Unsupported chemical formula {formula!r}")
    return tex


def formula_to_svg(formula: str, *, cat: str = "tex") -> str:
    """Return an optimized SVG file as a string."""
    svg_raw = render_formula(chem_to_tex(formula) if cat == "chem" else formula)
    return svg.optimize(svg_raw)


RE_STRIP_FORMULA = re.compile(r"^\s+|(?<!\\)\s+$")


def strip_formula(formula: str) -> str:
    r"""
    Strip the spaces around a formula, but not the one of a control space: `\varepsilon\ `.

    >>> strip_formula(" x < \\varepsilon\\  ")
    'x < \\varepsilon\\ '
    """
    return RE_STRIP_FORMULA.sub("", formula)


def convert_chem(match: str | re.Match[str], word: str) -> str:
    """Convert chemistry symbols to a base64 encoded GIF file.

    >>> convert_chem("<chem>foo</chem>", "foo")
    '<chem>foo</chem>'
    """
    formula = strip_formula(match.group(1) if isinstance(match, re.Match) else match)
    if "<chem>" in formula or "</chem>" in formula:
        return formula
    try:
        return formula_to_svg(formula, cat="chem")
    except Exception:
        log.exception("<chem> ERROR with %r in [%s]", formula, word)
        return formula


def convert_hiero(match: str | re.Match[str], word: str) -> str:
    """Convert hieroglyph symbols to a base64 encoded GIF file."""
    expr: str = (match.group(1) if isinstance(match, re.Match) else match).strip()
    return expr if "<hiero>" in expr or "</hiero>" in expr else render_hiero(expr)


def convert_math(match: str | re.Match[str], word: str) -> str:
    """Convert mathematics symbols to a base64 encoded GIF file.

    >>> convert_math("<math>foo</math>", "foo")
    '<math>foo</math>'
    """
    formula = strip_formula(match.group(1) if isinstance(match, re.Match) else match)
    if "<math>" in formula or "</math>" in formula:
        return formula
    try:
        return formula_to_svg(formula)
    except Exception:
        log.exception("<math> ERROR with %r in [%s]", formula, word)
        return formula


RE_FIND_TEMPLATES = re.compile(r"(\{\{(?!\}\})(?:[^{}]++|\{(?!\{)|\}(?!\}))++\}\})")
RE_FORMULAS = [
    ("chem", re.compile(r"<chem>(.+?)</chem>"), convert_chem),
    ("hiero", re.compile(r"<hiero>(.+?)</hiero>"), convert_hiero),
    ("math", re.compile(r"(?s)<math>(.+?)</math>"), convert_math),
]


def process_templates(
    word: str,
    wikicode: str,
    locale: str,
    *,
    callback: Callable[[str], str] = clean,
    templates_status: list[tuple[str, str]] | None = None,
    variant_only: bool = False,
) -> str:
    r"""Process all templates.

    It will also handle the <math> HTML tag as it is not part of the *clean()* function on purpose.

    >>> _ = context.reset("fr")
    >>> context.new_word("word")

    >>> process_templates("foo", "{{}}", "fr")
    '&lbrace;&lbrace;&rbrace;&rbrace;'
    >>> process_templates("foo", "{{unknown}}", "fr")
    ''
    >>> process_templates("foo", "{{!}}", "fr")
    '|'
    >>> process_templates("foo", "{{fchim|OH|2|{{!}}OH|2}}", "fr")  # TODO: this is wrong, `{{!}}` should be converted to `|`
    'OH<sub>2</sub><sub>OH</sub>2'
    >>> process_templates("EPR=ER", "{{fchim|ER{{=}}EPR}}", "fr")  # TODO: this is wrong, expecting `ER=EPR`
    'ER=EPR'

    >>> process_templates("octonion", " <math>V^n</math>", "fr")  # doctest: +ELLIPSIS
    '<svg ...'
    >>> process_templates("", r"<chem>C10H14N2O4</chem>", "fr") # doctest: +ELLIPSIS
    '<svg ...'
    >>> process_templates("test", r"<hiero>R11</hiero>", "fr")
    '<table class="mw-hiero-table mw-hiero-outer" dir="ltr" style=" border: 0; border-spacing: 0; font-size:1em;"><tr><td style="padding: 0; text-align: center; vertical-align: middle; font-size:1em;">\n<table class="mw-hiero-table" style="border: 0; border-spacing: 0; font-size:1em;"><tr>\n<td style="padding: 0; text-align: center; vertical-align: middle; font-size:1em;"><img src="data:image/gif;base64...'

    >>> process_templates("hasta", "<i>حتى</i>", "fr")
    'حتى'
    >>> process_templates("tasse", "<i>س tas'</i>", "fr")
    "س tas'"

    >>> process_templates("foo", "{{flexion|{{lien|terne|fr}}}}", "fr", variant_only=True)
    'terne'
    >>> process_templates("foo", "{{flexion|terne}}", "fr", variant_only=True)
    'terne'

    >>> statuses = []
    >>> process_templates("dinglenut", "{{#A particularly stupid person.|en}}", "en", templates_status=statuses)
    ''
    >>> statuses
    [('dinglenut', 'skipped')]
    """
    # Clean-up the code
    if not (text := callback(wikicode)):
        return ""

    formulas, text = save_formulas(text)

    # Special handling for `{{=}}` since it breaks template arguments logic
    text = text.replace("{{=}}", "SPECIALEQ")
    text = text.replace("{{}}", "&lbrace;&lbrace;&rbrace;&rbrace;")

    # {{foo}}
    # {{foo|bar}}
    # {{foo|{{bar}}|123}}
    # {{foo|{{bar|baz}}|123}}
    # {{foo|{{bar|lang|{{baz|args}}}}|123}}

    # Handle all templates
    last_template_idx = text.count("{{")
    current_template_idx = 0
    templates_ignored = lang.templates_ignored[locale]
    get_out = False
    while not get_out and (templates := RE_FIND_TEMPLATES.findall(text)):
        for tpl in templates:
            # Skip undesired templates
            if tpl.startswith(templates_ignored):
                new_text = ""

            # `variant_only` is True only when:
            #   1. It is predefined;
            #   2. And it is the last template in nested templates.
            #      Example: [FR] `{{flexion|{{lien|foo}}}}` where:
            #          - `lien` should be handled normaly;
            #          - while `flexion` should be handled as variant-specific.
            elif variant_only and current_template_idx == last_template_idx - 1:
                new_text = transform_variant(word, tpl[2:-2], locale)

            # Expand the template
            else:
                new_text = callback(context.expand(tpl, locale))
                if tpl == new_text:
                    get_out = True
                    break

            text = text.replace(tpl, new_text)

        current_template_idx += len(templates)

    text = restore_formulas(formulas, text)

    text = text.replace("SPECIALEQ", "=")

    # Handle <chem>, <hiero>, and <math>, HTML tags
    text = text.replace("&#92;", "\\")
    for tag, pattern, func in RE_FORMULAS:
        text = pattern.sub(partial(func, word=word), text)
        if f"<{tag}>" in text or f"</{tag}>" in text:
            raise ValueError(f"Missed <{tag}> HTML tag in {word!r}") from None

    # Issue #584: move Arabic/Persian characters out of italic tags
    text = _RE_ARABIC_PERSIAN.sub(r"\1", text)

    # Remove extra spaces (it happens when a template is ignored for instance)
    text = _RE_MULTIPLE_SPACES.sub(" ", text)
    text = _RE_SPACE_BEFORE_DOT.sub(".", text)

    # Catch incorrect wikitext, likely to be fixed on the Wiktionary directly
    if not KEEP_UNFINISHED and (
        bool(context.get_then_clear_errors())
        or f":{lang.module_trans[locale]}:" in text
        or f":{lang.template_trans[locale]}:" in text
        or ":Template:" in text
        or "{{" in text
        or "}}" in text
        or "<h1>" in text
        or "<h2>" in text
        or "<h3>" in text
        or "#ifeq:" in text
        or "⧼wikt" in text
        or "too deep recursion" in text
    ):
        if templates_status is not None:
            templates_status.append((word, "skipped"))
        return ""

    return text.strip()


def extract_keywords_from(parts: list[str]) -> defaultdict[str, str]:
    """
    Given a list of strings, extract strings containing an equal sign ("=").

    Return a *defaultdict(str)* with key=value extracted from the original list.

    The left part of the sign is used as the dict key and the right part as the value.
    When a string contains the sign, it is removed from the original list.

        >>> extract_keywords_from([])
        defaultdict(<class 'str'>, {})
        >>> extract_keywords_from(["foo"])
        defaultdict(<class 'str'>, {})
        >>> extract_keywords_from(["foo", "bar=baz"])
        defaultdict(<class 'str'>, {'bar': 'baz'})
        >>> extract_keywords_from(["foo", "bar=baz=ouf"])
        defaultdict(<class 'str'>, {'bar': 'baz=ouf'})
        >>> extract_keywords_from(["foo", "bar = baz=ouf"])
        defaultdict(<class 'str'>, {'bar': 'baz=ouf'})
        >>> extract_keywords_from(["foo", "<span style='font-variant:small-caps'>xix</span><sup>e</sup> s."])
        defaultdict(<class 'str'>, {})
        >>> extract_keywords_from(["foo", "À partir du <span style='font-variant:small-caps'>xix</span><sup>e</sup> siècle"])
        defaultdict(<class 'str'>, {})
        >>> extract_keywords_from(["foo", "bar='baz'"])
        defaultdict(<class 'str'>, {'bar': "'baz'"})
    """
    data = defaultdict(str)
    for part in parts.copy():
        if "=" in part:
            key, value = part.split("=", 1)

            # Prevent splitting such parts:
            #   "<span style='font-variant:small-caps'>xix</span><sup>e</sup> s.".
            #   "À partir du <span style='font-variant:small-caps'>xix</span><sup>e</sup> siècle".
            if key.endswith("<span style"):
                continue

            data[key.strip()] = value.strip()
            parts.pop(parts.index(part))
    return data


@lru_cache
def cache_interesting_sections(locale: str) -> re.Pattern[str]:
    equals = "=" * lang.section_level[locale]
    return re.compile(
        rf"(?im)^{equals}++[ ]*+(?:{'|'.join(re.escape(section) for section in lang.head_sections[locale])})"
    )


def extract_relevant_sections(wikitext: str, locale: str) -> str:
    """Extract relevant sections for the chosen locale from a given wikitext."""
    level = lang.section_level[locale]
    equals = "=" * level
    interesting_sections = cache_interesting_sections(locale)

    cleaned: list[str] = []
    in_expected_section = False
    for raw_line in wikitext.splitlines():
        if not (line := raw_line.strip()):
            continue
        if line.startswith(equals) and line[level] != "=":
            in_expected_section = interesting_sections.match(line) is not None
        if in_expected_section:
            cleaned.append(line)
    return "\n".join(cleaned) if cleaned else ""


def transform_variant(word: str, template: str, locale: str) -> str:
    parts_raw = template.split("|")
    parts = [p.strip().strip("\u200e") for p in parts_raw]
    tpl, *parts = parts

    if funcs := lang.variant_handlers[locale]:
        data = extract_keywords_from(parts)
        return funcs[tpl](tpl, parts, data, word)

    return ""


def table2html(word: str, locale: str, table: wikitextparser.Table) -> str:
    phrase = "<table>"
    style_table = 'style="border: 1px solid black; border-collapse: collapse; font-size: inherit;"'
    style_td = 'style="border: 1px solid black; padding: 0.2em 0.4em;"'
    phrase = f"<table {style_table}>"
    for row in table.cells(span=False):
        phrase += "<tr>"
        for cell in row:
            tag = "th" if cell.is_header else "td"
            phrase += f"<{tag} {style_td}>{process_templates(word, cell.value, locale)}</{tag}>"
        phrase += "</tr>"
    phrase += "</table>"
    return phrase


_RE_PARENS_WORD = re.compile(r"(\w+)\((\w+)\)(\w*)")


def remove_parens(text: str) -> str:
    """
    >>> remove_parens("atlase(r)ne")
    'atlaserne'
    >>> remove_parens("atlas(ser)")
    'atlasser'
    >>> remove_parens("atlas (ser) ne")
    'atlas (ser) ne'
    """
    if "(" in text:
        return _RE_PARENS_WORD.sub(r"\1\2\3", text)
    return text


def cleanup_rev_variant(form: str, *, rpl: list[str] | None = None, skip: set[str] | None = None) -> str:
    """
    >>> cleanup_rev_variant("mot (Français)")
    'mot'
    >>> cleanup_rev_variant("mot#Français")
    'mot'
    """
    cleaned = remove_parens(form).replace("&nbsp;", " ")
    for replacement in rpl or []:
        cleaned = cleaned.replace(replacement, "")
    cleaned = cleaned.strip(" []()/")

    for sep in (" (", "#"):
        if sep in cleaned:
            cleaned = cleaned.split(sep, 1)[0]

    if any(char in cleaned for char in "{|[]"):
        return ""

    if (to_skip := (skip or set())) and cleaned.lower() in to_skip:
        return ""

    return cleaned.strip()


def reconstruct_tpl(tpl: str, parts: list[str], data: defaultdict[str, str]) -> str:
    """
    >>> reconstruct_tpl("name", ["a", "", "b"], defaultdict(str, {"c": "", "d": "1"}))
    '{{name|a||b|c=|d=1}}'
    >>> reconstruct_tpl("name", [], defaultdict(str))
    '{{name}}'
    >>> reconstruct_tpl("name", [], defaultdict(str, {}))
    '{{name}}'
    >>> reconstruct_tpl("name", [""], defaultdict(str))
    '{{name|}}'
    """
    template = f"{{{{{tpl}"
    args = []
    if parts:
        args.extend(parts)
    if data:
        args.extend(f"{k}={v}" for k, v in data.items())
    if args:
        template += f"|{'|'.join(args)}"
    template += "}}"
    return template


_RE_CATEGORY = re.compile(r"\[\[[^\[\]|:]++:[^\[\]]*+\]\]")
_RE_EMPTY = re.compile(r"[—–\-?]?")
_RE_EMPTY_ITEMS = re.compile(r"(?m)^#[ ]*+[—–\-?][ ]*+$")


def attach_synonyms(code: str, meanings: str, synonyms: str, label: str, *, forms: tuple[str, ...] = ()) -> str:
    r"""
    Put the synonyms under their meaning, as a sub-definition, for Wiktionaries that write one line of synonyms
    per meaning, in the same order, with an empty line for a meaning without synonyms (like the RU and UK ones).
    As a list of their own, the synonyms would not be numbered like the meanings once the empty lines are dropped.

    `meanings` and `synonyms` are the titles of the level-4 sections, and `label` is put before the synonyms.
    The list is kept as it is when it cannot be matched with the meanings: more synonyms than meanings,
    synonyms of an empty meaning, lines that are not list items, or a template spanning several lines.
    A homonym without any meaning (only empty lines, or the `forms` templates of a page that is the form
    of another word) loses its synonyms: they would turn the form into a word of its own.
    Then the items that only hold a dash or a question mark (the empty lines) are removed from the whole page.

    >>> attach_synonyms("==== Значение ====\n# смысл 1\n#: пример\n# смысл 2\n# смысл 3\n\n==== Синонимы ====\n# [[а]], [[б]]\n# -\n# [[в]]\n\n==== Антонимы ====\n# [[г]]", "значение", "синонимы", "син.")
    "==== Значение ====\n# смысл 1\n#: пример\n## ''син.:'' [[а]], [[б]]\n# смысл 2\n# смысл 3\n## ''син.:'' [[в]]\n\n==== Антонимы ====\n# [[г]]"
    >>> attach_synonyms("====значення====\n# сенс\n====синоніми====\n# [[а]]", "значення", "синоніми", "син.")
    "====значення====\n# сенс\n## ''син.:'' [[а]]"
    >>> attach_synonyms("==== Значение ====\n# смысл 1\n==== Синонимы ====\n# [[а]]\n# [[б]]", "значение", "синонимы", "син.")
    '==== Значение ====\n# смысл 1\n==== Синонимы ====\n# [[а]]\n# [[б]]'
    >>> attach_synonyms("==== Значение ====\n# смысл 1\n# смысл 2\n==== Синонимы ====\n# \n# ?\n# [[а]]", "значение", "синонимы", "син.")
    '==== Значение ====\n# смысл 1\n# смысл 2\n==== Синонимы ====\n# \n\n# [[а]]'
    >>> attach_synonyms("==== Значение ====\n# смысл 1\n# \n==== Синонимы ====\n# [[а]]\n# [[б]]", "значение", "синонимы", "син.")
    '==== Значение ====\n# смысл 1\n# \n==== Синонимы ====\n# [[а]]\n# [[б]]'
    >>> attach_synonyms("==== Значение ====\n# смысл 1\n# смысл 2\n==== Синонимы ====\n#{{aslinks|а\n#б|#,}}", "значение", "синонимы", "син.")
    '==== Значение ====\n# смысл 1\n# смысл 2\n==== Синонимы ====\n#{{aslinks|а\n#б|#,}}'
    >>> attach_synonyms("==== Значение ====\n# смысл 1\n==== Синонимы ====\n* [[а]]", "значение", "синонимы", "син.")
    '==== Значение ====\n# смысл 1\n==== Синонимы ====\n* [[а]]'
    >>> attach_synonyms("=== Семантические свойства ===\n==== Значение ====\n# смысл\n=== Этимология ===\n==== Синонимы ====\n# [[а]]", "значение", "синонимы", "син.")
    '=== Семантические свойства ===\n==== Значение ====\n# смысл\n=== Этимология ===\n==== Синонимы ====\n# [[а]]'
    >>> attach_synonyms("==== Значение ====\n# \n==== Синонимы ====\n# [[а]]\n==== Антонимы ====", "значение", "синонимы", "син.")
    '==== Значение ====\n# \n==== Антонимы ===='
    >>> attach_synonyms("==== Значение ====\n# {{прич.|перекроить|прош|страд}}\n# \n==== Синонимы ====\n#перешитый\n#переделанный", "значение", "синонимы", "син.", forms=("{{прич.",))
    '==== Значение ====\n# {{прич.|перекроить|прош|страд}}\n# '
    >>> attach_synonyms("==== význam ====\n# smysl\n==== synonyma ====\n# [[a]]\n\n[[Kategorie:Česká substantiva]]", "význam", "synonyma", "syn.")
    "==== význam ====\n# smysl\n## ''syn.:'' [[a]]"
    """
    lines = code.split("\n")

    def is_item(line: str) -> bool:
        return line.startswith("#") and not line.startswith(("#:", "##", "#*"))

    def is_balanced(line: str) -> bool:
        return line.count("{{") == line.count("}}") and line.count("[[") == line.count("]]")

    def section_end(start: int) -> int:
        return next((n for n in range(start + 1, len(lines)) if lines[n].startswith("=")), len(lines))

    def level(line: str) -> int:
        return len(line) - len(line.lstrip("="))

    def title(line: str) -> str:
        return line.strip("= ").lower()

    drop: set[int] = set()
    insert: dict[int, str] = {}
    for start, line in enumerate(lines):
        if level(line) != 4 or title(line) != meanings:
            continue
        end = section_end(start)
        # The synonyms of the same homonym: the next level-4 section with that title, before any higher one
        syn_start = end
        while syn_start < len(lines) and level(lines[syn_start]) == 4:
            if title(lines[syn_start]) == synonyms:
                break
            syn_start = section_end(syn_start)
        else:
            continue
        syn_end = section_end(syn_start)
        items = [n for n in range(start + 1, end) if is_item(lines[n])]
        if not any(lines[n][1:].strip() and not lines[n][1:].lstrip().startswith(forms or ("\0",)) for n in items):
            drop.update(range(syn_start, syn_end))
            continue
        # The categories of the page can follow the last section: `[[Kategorie:Česká substantiva]]`
        syn_lines = [
            lines[n]
            for n in range(syn_start + 1, syn_end)
            if lines[n].strip() and not _RE_CATEGORY.fullmatch(lines[n].strip())
        ]
        if not all(is_item(line) and is_balanced(line) for line in syn_lines):
            continue
        texts = ["" if _RE_EMPTY.fullmatch(text := line[1:].strip()) else text for line in syn_lines]
        while texts and not texts[-1]:
            texts.pop()
        pairs = list(zip(items, texts))
        if len(texts) > len(items) or any(text and not lines[item][1:].strip() for item, text in pairs):
            continue
        for item, text in pairs:
            if text:
                # After the meaning and its own sub-items
                after = next((n for n in range(item + 1, end) if not lines[n].startswith(("#:", "##", "#*"))), end)
                insert[after - 1] = f"## ''{label}:'' {text}"
        drop.update(range(syn_start, syn_end))

    out: list[str] = []
    for n, line in enumerate(lines):
        if n not in drop:
            out.append(line)
        if n in insert:
            out.append(insert[n])
    return _RE_EMPTY_ITEMS.sub("", "\n".join(out))


_RE_NUMBERS = re.compile(r"\s*+(\d++)\s*+(?:[–-]\s*+(\d++)\s*+)?")


def attach_numbered_synonyms(code: str, meanings: str, synonyms: str, label: str, *, number: re.Pattern[str]) -> str:
    r"""
    Put the synonyms under their meaning, as a sub-definition, for Wiktionaries that write the numbers of the
    meanings in front of each line of synonyms, like `:[1, 2] [[flink]]` in DE.

    `meanings` and `synonyms` are the titles of the level-4 sections, `label` is put before the synonyms, and
    `number` is a regex for the start of a meaning or synonyms line, with the numbers as its first group.
    A line of synonyms goes under every meaning it refers to: `[1, 2]`, `[1–3]`. The list is kept as it is when
    a line has no number, or a number that is not the one of a meaning: `[1a]` refers to a sub-meaning, `[*]`.

    >>> number = re.compile(r":\[([^\]]*+)\][ ]*+")

    >>> attach_numbered_synonyms("==== {{Bedeutungen}} ====\n:[1] schnell\n:[2] klug\n:[3] jung\n==== {{Herkunft}} ====\n:von x\n==== {{Synonyme}} ====\n:[1] [[rasch]]\n:[1, 3] [[flink]]\n==== {{Beispiele}} ====\n:[1] Er ist schnell.", "{{bedeutungen}}", "{{synonyme}}", "Syn.", number=number)
    "==== {{Bedeutungen}} ====\n:[1] schnell\n## ''Syn.:'' [[rasch]]\n## ''Syn.:'' [[flink]]\n:[2] klug\n:[3] jung\n## ''Syn.:'' [[flink]]\n==== {{Herkunft}} ====\n:von x\n==== {{Beispiele}} ====\n:[1] Er ist schnell."
    >>> attach_numbered_synonyms("==== {{Bedeutungen}} ====\n:[1] schnell\n:[2] klug\n==== {{Synonyme}} ====\n:[1–2] [[gescheit]]", "{{bedeutungen}}", "{{synonyme}}", "Syn.", number=number)
    "==== {{Bedeutungen}} ====\n:[1] schnell\n## ''Syn.:'' [[gescheit]]\n:[2] klug\n## ''Syn.:'' [[gescheit]]"
    >>> attach_numbered_synonyms("==== {{Bedeutungen}} ====\n:[1] schnell\n::[1a] sehr schnell\n==== {{Synonyme}} ====\n:[1a] [[rasant]]", "{{bedeutungen}}", "{{synonyme}}", "Syn.", number=number)
    '==== {{Bedeutungen}} ====\n:[1] schnell\n::[1a] sehr schnell\n==== {{Synonyme}} ====\n:[1a] [[rasant]]'
    >>> attach_numbered_synonyms("==== {{Bedeutungen}} ====\n:[1] schnell\n==== {{Synonyme}} ====\n:[2] [[klug]]", "{{bedeutungen}}", "{{synonyme}}", "Syn.", number=number)
    '==== {{Bedeutungen}} ====\n:[1] schnell\n==== {{Synonyme}} ====\n:[2] [[klug]]'
    >>> attach_numbered_synonyms("==== {{Bedeutungen}} ====\n:[1] schnell\n==== {{Synonyme}} ====\n:''siehe auch:'' [[flott]]", "{{bedeutungen}}", "{{synonyme}}", "Syn.", number=number)
    "==== {{Bedeutungen}} ====\n:[1] schnell\n==== {{Synonyme}} ====\n:''siehe auch:'' [[flott]]"
    """
    lines = code.split("\n")

    def section_end(start: int) -> int:
        return next((n for n in range(start + 1, len(lines)) if lines[n].startswith("=")), len(lines))

    def level(line: str) -> int:
        return len(line) - len(line.lstrip("="))

    def title(line: str) -> str:
        return line.strip("= ").lower()

    def numbers(text: str) -> list[int]:
        """`1, 3–5` → `[1, 3, 4, 5]`, or an empty list when it is not only numbers."""
        found: list[int] = []
        for part in text.split(","):
            if not (match := _RE_NUMBERS.fullmatch(part)):
                return []
            first, last = int(match[1]), int(match[2] or match[1])
            found.extend(range(first, last + 1))
        return found

    drop: set[int] = set()
    insert: defaultdict[int, list[str]] = defaultdict(list)
    for start, line in enumerate(lines):
        if level(line) != 4 or title(line) != meanings:
            continue
        end = section_end(start)
        # The synonyms of the same homonym: the next level-4 section with that title, before any higher one
        syn_start = end
        while syn_start < len(lines) and level(lines[syn_start]) == 4:
            if title(lines[syn_start]) == synonyms:
                break
            syn_start = section_end(syn_start)
        else:
            continue
        syn_end = section_end(syn_start)
        meaning_lines: dict[int, int] = {}
        for n in range(start + 1, end):
            if (match := number.match(lines[n])) and len(found := numbers(match[1])) == 1:
                meaning_lines[found[0]] = n
        attached: defaultdict[int, list[str]] = defaultdict(list)
        for n in range(syn_start + 1, syn_end):
            # The categories of the page can follow the last section: `[[Kategorie:Deutsch]]`
            if not (text := lines[n].strip()) or _RE_CATEGORY.fullmatch(text):
                continue
            match = number.match(lines[n])
            refs = numbers(match[1]) if match else []
            synonym = lines[n][match.end() :].strip() if match else ""
            if not refs or not synonym or any(ref not in meaning_lines for ref in refs):
                break
            for ref in refs:
                attached[meaning_lines[ref]].append(f"## ''{label}:'' {synonym}")
        else:
            if attached:
                for n, sublines in attached.items():
                    insert[n].extend(sublines)
                drop.update(range(syn_start, syn_end))

    out: list[str] = []
    for n, line in enumerate(lines):
        if n not in drop:
            out.append(line)
        out.extend(insert.get(n, []))
    return "\n".join(out)


_STRESS_MARKS = "\u0300\u0301"
# In NFD, so without "ё", "й" and "ї", that are a base letter with a diacritic
_VOWELS = "аеиоуыэюяі"


def stress_word(word: str, spelling: str) -> str:
    """
    Return `word` with the stress marks of `spelling`, or an empty string when there are none to put.
    The spelling of a transcription follows the pronunciation ("синэкти́ческий" for "синектический"),
    so it is accepted when it has as many letters as the word, and most of them are the same.
    For the Cyrillic Wiktionaries (RU, UK).

    >>> stress_word("говорить", "говори́ть")
    'говори́ть'
    >>> stress_word("синектический", "синэкти́ческий")
    'синекти́ческий'
    >>> stress_word("Москва", "москва́")
    'Москва́'
    >>> stress_word("кое-где", "ко̀е-где́")
    'ко̀е-где́'
    >>> stress_word("железная дорога", "желе́зная доро́га")
    'желе́зная доро́га'
    >>> stress_word("стол", "стол")
    ''
    >>> stress_word("тёзка", "тёзка")
    ''
    >>> stress_word("стол", "сто́лик")
    ''
    >>> stress_word("монохориальный", "м̀онохориа́льный")
    ''
    >>> stress_word("железная дорога", "желе́зная-доро́га")
    ''
    >>> stress_word("говорити", "говори́ти")
    'говори́ти'
    >>> stress_word("хуй его знает", "ху́й его̏ зна́ет")
    'ху́й его зна́ет'
    """

    def letters(text: str) -> list[list[str]]:
        # Each letter (with its diacritics, like "й" or "ё") followed by its stress marks
        out: list[list[str]] = []
        for char in unicodedata.normalize("NFD", text.strip()):
            if char == "\u030f":  # "его̏": an unstressed word in transcriptions
                continue
            if out and unicodedata.combining(char):
                out[-1][1 if char in _STRESS_MARKS else 0] += char
            else:
                out.append([char, ""])
        return out

    word_letters, spelling_letters = letters(word), letters(spelling)
    if len(word_letters) != len(spelling_letters) or not any(marks for _, marks in spelling_letters):
        return ""
    pairs = list(zip(word_letters, spelling_letters))
    different = sum(a.lower() != b.lower() for (a, _), (b, _) in pairs)
    if different > len(word_letters) // 4 or any(a != b and (a in " -" or b in " -") for (a, _), (b, _) in pairs):
        return ""
    # A stress mark on a consonant is a typo: "м̀онохориа́льный"
    if any(marks and letter.lower() not in _VOWELS for (letter, _), (_, marks) in pairs):
        return ""
    return unicodedata.normalize("NFC", "".join(letter + marks for (letter, _), (_, marks) in pairs))
