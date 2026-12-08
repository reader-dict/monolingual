"""Turkish language."""

import re

from ... import context, lang, utils
from . import variant_handlers as variant_handlers_mod
from .variant_handlers import handlers as variant_handlers  # noqa: F401

LANG = __name__.rsplit(".", 1)[-1]

random_word_url = "https://tr.wiktionary.org/wiki/%C3%96zel:Rastgele"

module_trans = "Modül"
template_trans = "Şablon"

section_sublevels = (3, 4, 5)
head_sections = ("türkçe",)
etyl_section = ("köken",)
sections = (
    *etyl_section,
    "ad",  # noun
    "belirteç",  # adverb
    "çekimleme",  # inflections
    # "çeviriler",  # translations
    # "deyimler",  # derived terms
    "eylem",  # action (?)
    "edat",  # preposition
    # "kaynakça",  # bibliography
    "ön ad",  # first name
    "özel ad",  # proper noun
    "söyleniş",  # pronunciation
    "tanımlık",  # definition
    "yazılışlar",  # spellings
)

variant_templates = (
    "{{ad-hâl",
    "{{çekim",
    "{{hâl",
    "{{mastarı",
    "{{fiil",
    "{{flexion",
)

reverse_variant_titles = (
    "{{tr-ad-",
    "{{tr-çekim-",
    "{{tr-eylem-",
    "{{tr-kıyaslanamayan-",
)
reverse_variant_templates = ("{{rev-flexion",)

definitions_to_ignore = (
    "{{kökenisteniyor",  # etymology not provided
    "{{tanımisteniyor",  # incomplete definition
)

templates_ignored = (
    "{{audio",
    "{{clear",
    "{{özel ad",
    "{{ses",  # audio
)


RE_FIND_PRONS = re.compile(r"\{\{IPA(?:-Telaffuz)?\|[^\}\n]*+\}\}")


def find_pronunciations(code: str, locale: str) -> list[str]:
    """
    >>> find_pronunciations("", LANG)
    []

    >>> find_pronunciations("{{IPA|dil=tr|[ɪ‿.ˈnɛ jɑp.ɾɑc]}}", LANG)
    ['/ɪ‿.ˈnɛ jɑp.ɾɑc/']

    >>> find_pronunciations("{{IPA-Telaffuz|dil=tr|bacca:li'je|bacca:lijeˈleɾ}}", LANG)
    ["/bacca:li'je/", '/bacca:lijeˈleɾ/']
    """
    if tpl := RE_FIND_PRONS.search(code):
        parts = tpl[0][2:-2].split("|")[1:]
        utils.extract_keywords_from(parts)
        for idx in range(len(parts)):
            parts[idx] = f"/{parts[idx].strip('[/]')}/"
        return sorted(parts)

    return []


RE_FIND_VARIANT = re.compile(r"<i>\[\[[^|]++\|([^\]]++)\]\]</i>")


def adjust_wikicode(
    code: str,
    locale: str,
    *,
    templates_status: list[tuple[str, str]] | None = None,
    word: str = "",
) -> str:
    # sourcery skip: inline-immediately-returned-variable
    r"""
    >>> adjust_wikicode('==Türkçe==\n===Eylem===\n# ''[[kenetlemek]]'' [[eylem]]inin [[bildirme kipi]] [[öğrenilen geçmiş zaman]] 2. [[çokluk]] şahıs [[olumlu]] çekimi', LANG)
    '==Türkçe==\n===Eylem===\n# [[kenetlemek]] [[eylem]]inin [[bildirme kipi]] [[öğrenilen geçmiş zaman]] 2. [[çokluk]] şahıs [[olumlu]] çekimi'

    >>> _ = context.reset(LANG)

    >>> context.new_word("bulmacamda")
    >>> adjust_wikicode('==Türkçe==\n===Ad===\n# {{tr-ünlü-çekimi}}', LANG, word="bulmacamda")
    '==Türkçe==\n===Ad===\n# {{flexion|bulmaca}}'

    >>> context.new_word("duyulmaya")
    >>> adjust_wikicode('==Türkçe==\n===Ad===\n# {{tr-ma/me-çekim}}', LANG, word="duyulmaya")
    '==Türkçe==\n===Ad===\n# {{flexion|duyulma}}'

    >>> context.new_word("sarman")
    >>> adjust_wikicode('==Türkçe==\n{{tr-ad-tablo}}', LANG, word="sarman")
    '==Türkçe==\n# {{rev-flexion|sarmana}}\n# {{rev-flexion|sarmanda}}\n# {{rev-flexion|sarmandan}}\n# {{rev-flexion|sarmanlar}}\n# {{rev-flexion|sarmanlara}}\n# {{rev-flexion|sarmanlarda}}\n# {{rev-flexion|sarmanlardan}}\n# {{rev-flexion|sarmanları}}\n# {{rev-flexion|sarmanlarım}}\n# {{rev-flexion|sarmanlarıma}}\n# {{rev-flexion|sarmanlarımda}}\n# {{rev-flexion|sarmanlarımdan}}\n# {{rev-flexion|sarmanlarımı}}\n# {{rev-flexion|sarmanlarımın}}\n# {{rev-flexion|sarmanlarımız}}\n# {{rev-flexion|sarmanlarımıza}}\n# {{rev-flexion|sarmanlarımızda}}\n# {{rev-flexion|sarmanlarımızdan}}\n# {{rev-flexion|sarmanlarımızı}}\n# {{rev-flexion|sarmanlarımızın}}\n# {{rev-flexion|sarmanların}}\n# {{rev-flexion|sarmanlarına}}\n# {{rev-flexion|sarmanlarında}}\n# {{rev-flexion|sarmanlarından}}\n# {{rev-flexion|sarmanlarını}}\n# {{rev-flexion|sarmanlarının}}\n# {{rev-flexion|sarmanlarınız}}\n# {{rev-flexion|sarmanlarınıza}}\n# {{rev-flexion|sarmanlarınızda}}\n# {{rev-flexion|sarmanlarınızdan}}\n# {{rev-flexion|sarmanlarınızı}}\n# {{rev-flexion|sarmanlarınızın}}\n# {{rev-flexion|sarmanı}}\n# {{rev-flexion|sarmanım}}\n# {{rev-flexion|sarmanıma}}\n# {{rev-flexion|sarmanımda}}\n# {{rev-flexion|sarmanımdan}}\n# {{rev-flexion|sarmanımı}}\n# {{rev-flexion|sarmanımın}}\n# {{rev-flexion|sarmanımız}}\n# {{rev-flexion|sarmanımıza}}\n# {{rev-flexion|sarmanımızda}}\n# {{rev-flexion|sarmanımızdan}}\n# {{rev-flexion|sarmanımızı}}\n# {{rev-flexion|sarmanımızın}}\n# {{rev-flexion|sarmanın}}\n# {{rev-flexion|sarmanına}}\n# {{rev-flexion|sarmanında}}\n# {{rev-flexion|sarmanından}}\n# {{rev-flexion|sarmanını}}\n# {{rev-flexion|sarmanının}}\n# {{rev-flexion|sarmanınız}}\n# {{rev-flexion|sarmanınıza}}\n# {{rev-flexion|sarmanınızda}}\n# {{rev-flexion|sarmanınızdan}}\n# {{rev-flexion|sarmanınızı}}\n# {{rev-flexion|sarmanınızın}}'

    >>> context.new_word("giymek")
    >>> adjust_wikicode('{{tr-eylem-tablo}}', LANG, word="giymek")
    '# {{rev-flexion|giy}}\n# {{rev-flexion|giydi}}\n# {{rev-flexion|giydik}}\n# {{rev-flexion|giydikleri}}\n# {{rev-flexion|giydikse}}\n# {{rev-flexion|giydikti}}\n# {{rev-flexion|giydikçe}}\n# {{rev-flexion|giydiler}}\n# {{rev-flexion|giydilerdi}}\n# {{rev-flexion|giydilerse}}\n# {{rev-flexion|giydim}}\n# {{rev-flexion|giydimdi}}\n# {{rev-flexion|giydimse}}\n# {{rev-flexion|giydin}}\n# {{rev-flexion|giydindi}}\n# {{rev-flexion|giydiniz}}\n# {{rev-flexion|giydinizdi}}\n# {{rev-flexion|giydinizse}}\n# {{rev-flexion|giydinse}}\n# {{rev-flexion|giydiydi}}\n# {{rev-flexion|giydiydik}}\n# {{rev-flexion|giydiydiler}}\n# {{rev-flexion|giydiydim}}\n# {{rev-flexion|giydiydin}}\n# {{rev-flexion|giydiydiniz}}\n# {{rev-flexion|giydiyse}}\n# {{rev-flexion|giydiysek}}\n# {{rev-flexion|giydiyseler}}\n# {{rev-flexion|giydiysem}}\n# {{rev-flexion|giydiysen}}\n# {{rev-flexion|giydiyseniz}}\n# {{rev-flexion|giydiği}}\n# {{rev-flexion|giydiğim}}\n# {{rev-flexion|giydiğimiz}}\n# {{rev-flexion|giydiğin}}\n# {{rev-flexion|giydiğiniz}}\n# {{rev-flexion|giye}}\n# {{rev-flexion|giye giye}}\n# {{rev-flexion|giyecek}}\n# {{rev-flexion|giyecekken}}\n# {{rev-flexion|giyecekler}}\n# {{rev-flexion|giyeceklerdi}}\n# {{rev-flexion|giyecekleri}}\n# {{rev-flexion|giyeceklermiş}}\n# {{rev-flexion|giyeceklerse}}\n# {{rev-flexion|giyecekmiş}}\n# {{rev-flexion|giyecekmişim}}\n# {{rev-flexion|giyecekmişiz}}\n# {{rev-flexion|giyecekmişler}}\n# {{rev-flexion|giyecekmişsin}}\n# {{rev-flexion|giyecekmişsiniz}}\n# {{rev-flexion|giyecekse}}\n# {{rev-flexion|giyeceksek}}\n# {{rev-flexion|giyecekseler}}\n# {{rev-flexion|giyeceksem}}\n# {{rev-flexion|giyeceksen}}\n# {{rev-flexion|giyecekseniz}}\n# {{rev-flexion|giyeceksin}}\n# {{rev-flexion|giyeceksiniz}}\n# {{rev-flexion|giyecekti}}\n# {{rev-flexion|giyecektik}}\n# {{rev-flexion|giyecektiler}}\n# {{rev-flexion|giyecektim}}\n# {{rev-flexion|giyecektin}}\n# {{rev-flexion|giyecektiniz}}\n# {{rev-flexion|giyecekçesine}}\n# {{rev-flexion|giyeceği}}\n# {{rev-flexion|giyeceğim}}\n# {{rev-flexion|giyeceğimiz}}\n# {{rev-flexion|giyeceğin}}\n# {{rev-flexion|giyeceğiniz}}\n# {{rev-flexion|giyeceğiz}}\n# {{rev-flexion|giyeler}}\n# {{rev-flexion|giyelerdi}}\n# {{rev-flexion|giyelermiş}}\n# {{rev-flexion|giyeli}}\n# {{rev-flexion|giyelim}}\n# {{rev-flexion|giyen}}\n# {{rev-flexion|giyer}}\n# {{rev-flexion|giyer giymez}}\n# {{rev-flexion|giyercesine}}\n# {{rev-flexion|giyerdi}}\n# {{rev-flexion|giyerdik}}\n# {{rev-flexion|giyerdiler}}\n# {{rev-flexion|giyerdim}}\n# {{rev-flexion|giyerdin}}\n# {{rev-flexion|giyerdiniz}}\n# {{rev-flexion|giyerek}}\n# {{rev-flexion|giyerim}}\n# {{rev-flexion|giyeriz}}\n# {{rev-flexion|giyerken}}\n# {{rev-flexion|giyerler}}\n# {{rev-flexion|giyerlerdi}}\n# {{rev-flexion|giyerlermiş}}\n# {{rev-flexion|giyerlerse}}\n# {{rev-flexion|giyermiş}}\n# {{rev-flexion|giyermişim}}\n# {{rev-flexion|giyermişiz}}\n# {{rev-flexion|giyermişler}}\n# {{rev-flexion|giyermişsin}}\n# {{rev-flexion|giyermişsiniz}}\n# {{rev-flexion|giyerse}}\n# {{rev-flexion|giyersek}}\n# {{rev-flexion|giyerseler}}\n# {{rev-flexion|giyersem}}\n# {{rev-flexion|giyersen}}\n# {{rev-flexion|giyerseniz}}\n# {{rev-flexion|giyersin}}\n# {{rev-flexion|giyersiniz}}\n# {{rev-flexion|giyesi}}\n# {{rev-flexion|giyesin}}\n# {{rev-flexion|giyesiniz}}\n# {{rev-flexion|giyesiye}}\n# {{rev-flexion|giyeydi}}\n# {{rev-flexion|giyeydik}}\n# {{rev-flexion|giyeydiler}}\n# {{rev-flexion|giyeydim}}\n# {{rev-flexion|giyeydin}}\n# {{rev-flexion|giyeydiniz}}\n# {{rev-flexion|giyeyim}}\n# {{rev-flexion|giyeymiş}}\n# {{rev-flexion|giyeymişim}}\n# {{rev-flexion|giyeymişiz}}\n# {{rev-flexion|giyeymişler}}\n# {{rev-flexion|giyeymişsin}}\n# {{rev-flexion|giyeymişsiniz}}\n# {{rev-flexion|giyin}}\n# {{rev-flexion|giyince}}\n# {{rev-flexion|giyiniz}}\n# {{rev-flexion|giyip}}\n# {{rev-flexion|giyiyor}}\n# {{rev-flexion|giyiyorcasına}}\n# {{rev-flexion|giyiyordu}}\n# {{rev-flexion|giyiyorduk}}\n# {{rev-flexion|giyiyordular}}\n# {{rev-flexion|giyiyordum}}\n# {{rev-flexion|giyiyordun}}\n# {{rev-flexion|giyiyordunuz}}\n# {{rev-flexion|giyiyorken}}\n# {{rev-flexion|giyiyorlar}}\n# {{rev-flexion|giyiyorlardı}}\n# {{rev-flexion|giyiyorlarmış}}\n# {{rev-flexion|giyiyorlarsa}}\n# {{rev-flexion|giyiyormuş}}\n# {{rev-flexion|giyiyormuşlar}}\n# {{rev-flexion|giyiyormuşsun}}\n# {{rev-flexion|giyiyormuşsunuz}}\n# {{rev-flexion|giyiyormuşum}}\n# {{rev-flexion|giyiyormuşuz}}\n# {{rev-flexion|giyiyorsa}}\n# {{rev-flexion|giyiyorsak}}\n# {{rev-flexion|giyiyorsalar}}\n# {{rev-flexion|giyiyorsam}}\n# {{rev-flexion|giyiyorsan}}\n# {{rev-flexion|giyiyorsanız}}\n# {{rev-flexion|giyiyorsun}}\n# {{rev-flexion|giyiyorsunuz}}\n# {{rev-flexion|giyiyorum}}\n# {{rev-flexion|giyiyoruz}}\n# {{rev-flexion|giyiş}}\n# {{rev-flexion|giyme}}\n# {{rev-flexion|giymeden}}\n# {{rev-flexion|giymedi}}\n# {{rev-flexion|giymedik}}\n# {{rev-flexion|giymedikleri}}\n# {{rev-flexion|giymedikse}}\n# {{rev-flexion|giymedikti}}\n# {{rev-flexion|giymedikçe}}\n# {{rev-flexion|giymediler}}\n# {{rev-flexion|giymedilerdi}}\n# {{rev-flexion|giymedilerse}}\n# {{rev-flexion|giymedim}}\n# {{rev-flexion|giymedimdi}}\n# {{rev-flexion|giymedimse}}\n# {{rev-flexion|giymedin}}\n# {{rev-flexion|giymedindi}}\n# {{rev-flexion|giymediniz}}\n# {{rev-flexion|giymedinizdi}}\n# {{rev-flexion|giymedinizse}}\n# {{rev-flexion|giymedinse}}\n# {{rev-flexion|giymediydi}}\n# {{rev-flexion|giymediydik}}\n# {{rev-flexion|giymediydiler}}\n# {{rev-flexion|giymediydim}}\n# {{rev-flexion|giymediydin}}\n# {{rev-flexion|giymediydiniz}}\n# {{rev-flexion|giymediyse}}\n# {{rev-flexion|giymediysek}}\n# {{rev-flexion|giymediyseler}}\n# {{rev-flexion|giymediysem}}\n# {{rev-flexion|giymediysen}}\n# {{rev-flexion|giymediyseniz}}\n# {{rev-flexion|giymediği}}\n# {{rev-flexion|giymediğim}}\n# {{rev-flexion|giymediğimiz}}\n# {{rev-flexion|giymediğin}}\n# {{rev-flexion|giymediğiniz}}\n# {{rev-flexion|giymeksizin}}\n# {{rev-flexion|giymeli}}\n# {{rev-flexion|giymeliler}}\n# {{rev-flexion|giymelilerdi}}\n# {{rev-flexion|giymelilermiş}}\n# {{rev-flexion|giymelilerse}}\n# {{rev-flexion|giymelisin}}\n# {{rev-flexion|giymelisiniz}}\n# {{rev-flexion|giymeliydi}}\n# {{rev-flexion|giymeliydik}}\n# {{rev-flexion|giymeliydiler}}\n# {{rev-flexion|giymeliydim}}\n# {{rev-flexion|giymeliydin}}\n# {{rev-flexion|giymeliydiniz}}\n# {{rev-flexion|giymeliyim}}\n# {{rev-flexion|giymeliyiz}}\n# {{rev-flexion|giymeliymiş}}\n# {{rev-flexion|giymeliymişim}}\n# {{rev-flexion|giymeliymişiz}}\n# {{rev-flexion|giymeliymişler}}\n# {{rev-flexion|giymeliymişsin}}\n# {{rev-flexion|giymeliymişsiniz}}\n# {{rev-flexion|giymeliyse}}\n# {{rev-flexion|giymeliysek}}\n# {{rev-flexion|giymeliyseler}}\n# {{rev-flexion|giymeliysem}}\n# {{rev-flexion|giymeliysen}}\n# {{rev-flexion|giymeliyseniz}}\n# {{rev-flexion|giymem}}\n# {{rev-flexion|giymeme}}\n# {{rev-flexion|giymemek}}\n# {{rev-flexion|giymemeli}}\n# {{rev-flexion|giymemeliler}}\n# {{rev-flexion|giymemelilerdi}}\n# {{rev-flexion|giymemelilermiş}}\n# {{rev-flexion|giymemelilerse}}\n# {{rev-flexion|giymemelisin}}\n# {{rev-flexion|giymemelisiniz}}\n# {{rev-flexion|giymemeliydi}}\n# {{rev-flexion|giymemeliydik}}\n# {{rev-flexion|giymemeliydiler}}\n# {{rev-flexion|giymemeliydim}}\n# {{rev-flexion|giymemeliydin}}\n# {{rev-flexion|giymemeliydiniz}}\n# {{rev-flexion|giymemeliyim}}\n# {{rev-flexion|giymemeliyiz}}\n# {{rev-flexion|giymemeliymiş}}\n# {{rev-flexion|giymemeliymişim}}\n# {{rev-flexion|giymemeliymişiz}}\n# {{rev-flexion|giymemeliymişler}}\n# {{rev-flexion|giymemeliymişsin}}\n# {{rev-flexion|giymemeliymişsiniz}}\n# {{rev-flexion|giymemeliyse}}\n# {{rev-flexion|giymemeliysek}}\n# {{rev-flexion|giymemeliyseler}}\n# {{rev-flexion|giymemeliysem}}\n# {{rev-flexion|giymemeliysen}}\n# {{rev-flexion|giymemeliyseniz}}\n# {{rev-flexion|giymemiş}}\n# {{rev-flexion|giymemişim}}\n# {{rev-flexion|giymemişiz}}\n# {{rev-flexion|giymemişken}}\n# {{rev-flexion|giymemişler}}\n# {{rev-flexion|giymemişlerdi}}\n# {{rev-flexion|giymemişlermiş}}\n# {{rev-flexion|giymemişlerse}}\n# {{rev-flexion|giymemişmiş}}\n# {{rev-flexion|giymemişmişim}}\n# {{rev-flexion|giymemişmişiz}}\n# {{rev-flexion|giymemişmişler}}\n# {{rev-flexion|giymemişmişsin}}\n# {{rev-flexion|giymemişmişsiniz}}\n# {{rev-flexion|giymemişse}}\n# {{rev-flexion|giymemişsek}}\n# {{rev-flexion|giymemişseler}}\n# {{rev-flexion|giymemişsem}}\n# {{rev-flexion|giymemişsen}}\n# {{rev-flexion|giymemişseniz}}\n# {{rev-flexion|giymemişsin}}\n# {{rev-flexion|giymemişsiniz}}\n# {{rev-flexion|giymemişti}}\n# {{rev-flexion|giymemiştik}}\n# {{rev-flexion|giymemiştiler}}\n# {{rev-flexion|giymemiştim}}\n# {{rev-flexion|giymemiştin}}\n# {{rev-flexion|giymemiştiniz}}\n# {{rev-flexion|giymemişçesine}}\n# {{rev-flexion|giymese}}\n# {{rev-flexion|giymesek}}\n# {{rev-flexion|giymeseler}}\n# {{rev-flexion|giymeselerdi}}\n# {{rev-flexion|giymeselermiş}}\n# {{rev-flexion|giymesem}}\n# {{rev-flexion|giymesen}}\n# {{rev-flexion|giymeseniz}}\n# {{rev-flexion|giymeseydi}}\n# {{rev-flexion|giymeseydik}}\n# {{rev-flexion|giymeseydiler}}\n# {{rev-flexion|giymeseydim}}\n# {{rev-flexion|giymeseydin}}\n# {{rev-flexion|giymeseydiniz}}\n# {{rev-flexion|giymeseymiş}}\n# {{rev-flexion|giymeseymişim}}\n# {{rev-flexion|giymeseymişiz}}\n# {{rev-flexion|giymeseymişler}}\n# {{rev-flexion|giymeseymişsin}}\n# {{rev-flexion|giymeseymişsiniz}}\n# {{rev-flexion|giymesin}}\n# {{rev-flexion|giymesinler}}\n# {{rev-flexion|giymeye}}\n# {{rev-flexion|giymeye giymeye}}\n# {{rev-flexion|giymeyecek}}\n# {{rev-flexion|giymeyecekken}}\n# {{rev-flexion|giymeyecekler}}\n# {{rev-flexion|giymeyeceklerdi}}\n# {{rev-flexion|giymeyecekleri}}\n# {{rev-flexion|giymeyeceklermiş}}\n# {{rev-flexion|giymeyeceklerse}}\n# {{rev-flexion|giymeyecekmiş}}\n# {{rev-flexion|giymeyecekmişim}}\n# {{rev-flexion|giymeyecekmişiz}}\n# {{rev-flexion|giymeyecekmişler}}\n# {{rev-flexion|giymeyecekmişsin}}\n# {{rev-flexion|giymeyecekmişsiniz}}\n# {{rev-flexion|giymeyecekse}}\n# {{rev-flexion|giymeyeceksek}}\n# {{rev-flexion|giymeyecekseler}}\n# {{rev-flexion|giymeyeceksem}}\n# {{rev-flexion|giymeyeceksen}}\n# {{rev-flexion|giymeyecekseniz}}\n# {{rev-flexion|giymeyeceksin}}\n# {{rev-flexion|giymeyeceksiniz}}\n# {{rev-flexion|giymeyecekti}}\n# {{rev-flexion|giymeyecektik}}\n# {{rev-flexion|giymeyecektiler}}\n# {{rev-flexion|giymeyecektim}}\n# {{rev-flexion|giymeyecektin}}\n# {{rev-flexion|giymeyecektiniz}}\n# {{rev-flexion|giymeyecekçesine}}\n# {{rev-flexion|giymeyeceği}}\n# {{rev-flexion|giymeyeceğim}}\n# {{rev-flexion|giymeyeceğimiz}}\n# {{rev-flexion|giymeyeceğin}}\n# {{rev-flexion|giymeyeceğiniz}}\n# {{rev-flexion|giymeyeceğiz}}\n# {{rev-flexion|giymeyeler}}\n# {{rev-flexion|giymeyelerdi}}\n# {{rev-flexion|giymeyelermiş}}\n# {{rev-flexion|giymeyeli}}\n# {{rev-flexion|giymeyelim}}\n# {{rev-flexion|giymeyen}}\n# {{rev-flexion|giymeyerek}}\n# {{rev-flexion|giymeyesi}}\n# {{rev-flexion|giymeyesin}}\n# {{rev-flexion|giymeyesiniz}}\n# {{rev-flexion|giymeyesiye}}\n# {{rev-flexion|giymeyeydi}}\n# {{rev-flexion|giymeyeydik}}\n# {{rev-flexion|giymeyeydiler}}\n# {{rev-flexion|giymeyeydim}}\n# {{rev-flexion|giymeyeydin}}\n# {{rev-flexion|giymeyeydiniz}}\n# {{rev-flexion|giymeyeyim}}\n# {{rev-flexion|giymeyeymiş}}\n# {{rev-flexion|giymeyeymişim}}\n# {{rev-flexion|giymeyeymişiz}}\n# {{rev-flexion|giymeyeymişler}}\n# {{rev-flexion|giymeyeymişsin}}\n# {{rev-flexion|giymeyeymişsiniz}}\n# {{rev-flexion|giymeyin}}\n# {{rev-flexion|giymeyince}}\n# {{rev-flexion|giymeyiniz}}\n# {{rev-flexion|giymeyip}}\n# {{rev-flexion|giymeyiz}}\n# {{rev-flexion|giymeyiş}}\n# {{rev-flexion|giymez}}\n# {{rev-flexion|giymezcesine}}\n# {{rev-flexion|giymezdi}}\n# {{rev-flexion|giymezdik}}\n# {{rev-flexion|giymezdiler}}\n# {{rev-flexion|giymezdim}}\n# {{rev-flexion|giymezdin}}\n# {{rev-flexion|giymezdiniz}}\n# {{rev-flexion|giymezken}}\n# {{rev-flexion|giymezler}}\n# {{rev-flexion|giymezlerdi}}\n# {{rev-flexion|giymezlermiş}}\n# {{rev-flexion|giymezlerse}}\n# {{rev-flexion|giymezmiş}}\n# {{rev-flexion|giymezmişim}}\n# {{rev-flexion|giymezmişiz}}\n# {{rev-flexion|giymezmişler}}\n# {{rev-flexion|giymezmişsin}}\n# {{rev-flexion|giymezmişsiniz}}\n# {{rev-flexion|giymezse}}\n# {{rev-flexion|giymezsek}}\n# {{rev-flexion|giymezseler}}\n# {{rev-flexion|giymezsem}}\n# {{rev-flexion|giymezsen}}\n# {{rev-flexion|giymezseniz}}\n# {{rev-flexion|giymezsin}}\n# {{rev-flexion|giymezsiniz}}\n# {{rev-flexion|giymiyor}}\n# {{rev-flexion|giymiyorcasına}}\n# {{rev-flexion|giymiyordu}}\n# {{rev-flexion|giymiyorduk}}\n# {{rev-flexion|giymiyordular}}\n# {{rev-flexion|giymiyordum}}\n# {{rev-flexion|giymiyordun}}\n# {{rev-flexion|giymiyordunuz}}\n# {{rev-flexion|giymiyorken}}\n# {{rev-flexion|giymiyorlar}}\n# {{rev-flexion|giymiyorlardı}}\n# {{rev-flexion|giymiyorlarmış}}\n# {{rev-flexion|giymiyorlarsa}}\n# {{rev-flexion|giymiyormuş}}\n# {{rev-flexion|giymiyormuşlar}}\n# {{rev-flexion|giymiyormuşsun}}\n# {{rev-flexion|giymiyormuşsunuz}}\n# {{rev-flexion|giymiyormuşum}}\n# {{rev-flexion|giymiyormuşuz}}\n# {{rev-flexion|giymiyorsa}}\n# {{rev-flexion|giymiyorsak}}\n# {{rev-flexion|giymiyorsalar}}\n# {{rev-flexion|giymiyorsam}}\n# {{rev-flexion|giymiyorsan}}\n# {{rev-flexion|giymiyorsanız}}\n# {{rev-flexion|giymiyorsun}}\n# {{rev-flexion|giymiyorsunuz}}\n# {{rev-flexion|giymiyorum}}\n# {{rev-flexion|giymiyoruz}}\n# {{rev-flexion|giymiş}}\n# {{rev-flexion|giymişim}}\n# {{rev-flexion|giymişiz}}\n# {{rev-flexion|giymişken}}\n# {{rev-flexion|giymişler}}\n# {{rev-flexion|giymişlerdi}}\n# {{rev-flexion|giymişlermiş}}\n# {{rev-flexion|giymişlerse}}\n# {{rev-flexion|giymişmiş}}\n# {{rev-flexion|giymişmişim}}\n# {{rev-flexion|giymişmişiz}}\n# {{rev-flexion|giymişmişler}}\n# {{rev-flexion|giymişmişsin}}\n# {{rev-flexion|giymişmişsiniz}}\n# {{rev-flexion|giymişse}}\n# {{rev-flexion|giymişsek}}\n# {{rev-flexion|giymişseler}}\n# {{rev-flexion|giymişsem}}\n# {{rev-flexion|giymişsen}}\n# {{rev-flexion|giymişseniz}}\n# {{rev-flexion|giymişsin}}\n# {{rev-flexion|giymişsiniz}}\n# {{rev-flexion|giymişti}}\n# {{rev-flexion|giymiştik}}\n# {{rev-flexion|giymiştiler}}\n# {{rev-flexion|giymiştim}}\n# {{rev-flexion|giymiştin}}\n# {{rev-flexion|giymiştiniz}}\n# {{rev-flexion|giymişçesine}}\n# {{rev-flexion|giyse}}\n# {{rev-flexion|giysek}}\n# {{rev-flexion|giyseler}}\n# {{rev-flexion|giyselerdi}}\n# {{rev-flexion|giyselermiş}}\n# {{rev-flexion|giysem}}\n# {{rev-flexion|giysen}}\n# {{rev-flexion|giyseniz}}\n# {{rev-flexion|giyseydi}}\n# {{rev-flexion|giyseydik}}\n# {{rev-flexion|giyseydiler}}\n# {{rev-flexion|giyseydim}}\n# {{rev-flexion|giyseydin}}\n# {{rev-flexion|giyseydiniz}}\n# {{rev-flexion|giyseymiş}}\n# {{rev-flexion|giyseymişim}}\n# {{rev-flexion|giyseymişiz}}\n# {{rev-flexion|giyseymişler}}\n# {{rev-flexion|giyseymişsin}}\n# {{rev-flexion|giyseymişsiniz}}\n# {{rev-flexion|giysin}}\n# {{rev-flexion|giysinler}}'
    """

    #
    # Variants
    #

    lines: list[str] = []
    for line in code.splitlines():
        if line.startswith("#") and line.endswith(("-çekimi}}", "-çekim}}")):
            expanded = context.expand(line.removeprefix("#").strip(), LANG)
            if variant := RE_FIND_VARIANT.search(expanded):
                line = f"# {{{{flexion|{variant[1]}}}}}"
        lines.append(line)
    code = "\n".join(lines)

    #
    # Reverse variants
    #

    interesting_reverse_variant_titles = lang.reverse_variant_titles[locale]
    if any(tpl in code for tpl in interesting_reverse_variant_titles):
        pattern = re.compile(
            rf"(\{{\{{(?:{'|'.join(tpl[2:] for tpl in interesting_reverse_variant_titles)})[^}}]*+\}}\}})"
        )
        cleaned: list[str] = []

        for line in code.splitlines():
            if not any(tpl in line for tpl in interesting_reverse_variant_titles):
                cleaned.append(line)
                continue

            for tpl in pattern.findall(line):
                tpl_name = tpl[2 : max(0, tpl.find("|")) or tpl.find("}")].strip(" \u200e")
                variant_handlers_mod.append_to_reverse_variants(tpl_name)
                forms = utils.process_templates(word, tpl, locale, templates_status=templates_status, variant_only=True)
                cleaned.extend(f"# {{{{rev-flexion|{form}}}}}" for form in sorted(forms.split("|")) if form)

        code = "\n".join(cleaned)

    return code
