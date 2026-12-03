import os
import re
from collections.abc import Callable
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from wikidict import context, parse


@pytest.fixture(autouse=True)
def setup_lua_ctx(craft_data: Callable[[str], bytes]) -> None:
    output_dir = Path(os.environ["CWD"]) / "data" / "fr"

    # Delete an previously created file to cover the save() part
    for file in output_dir.glob("*.sqlite"):
        print(f"Deleting {file}")
        file.unlink()

    # Ensure there is data to process.
    compressed = craft_data("fr")
    (output_dir / "pages-20201217.xml.bz2").write_bytes(compressed)

    with patch.object(context, "init_interwiki_map", Mock()):
        assert context.reset("fr", db_already_setup=False)


def save(path: Path, content: str) -> Path:
    file = path / "page.xml"
    file.write_text(content, encoding="utf-8")
    return file


def test_simple() -> None:
    assert parse.main("fr") == 0


def test_no_xml_file() -> None:
    with patch.object(parse, "get_latest_xml_file", return_value=None):
        assert parse.main("fr") == 1


def test_parse_restricted_word(tmp_path: Path) -> None:
    """For instance, "cunnilingus" was filtered out. Ensure no regressions."""
    file = save(
        tmp_path,
        """\
<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/" xml:lang="fr">
  <page>
    <title>cunnilingus</title>
    <ns>0</ns>
    <id>27758</id>
    <restrictions>edit=autoconfirmed:move=autoconfirmed</restrictions>
    <revision>
        <id>27636792</id>
        <parentid>27249625</parentid>
        <timestamp>2020-04-05T23:27:40Z</timestamp>
        <contributor>
            <username>Alice</username>
            <id>-42</id>
        </contributor>
        <minor />
        <comment></comment>
        <model>wikitext</model>
        <format>text/x-wiki</format>
        <text bytes="292" xml:space="preserve">{{voir|Cunnilingus}}

== {{langue|fr}} ==
=== {{S|nom|fr}} ===
{{fr-inv|ky.ni.lɛ̃.gys|sp=1}}
[[Fichier:Édouard-Henri Avril (23).jpg|thumb|Un '''cunnilingus''']]
'''cunnilingus''' {{pron|ky.ni.lɛ̃.ɡys|fr}} {{m}}, {{sp}}
# {{sexe|fr}} [[excitation|Excitation]] [[buccal]]e des [[organe]]s [[génitaux]] [[féminins]].</text>
        <sha1>aimljsg0qagdsp5yyz38fgv3rh0ksm1</sha1>
    </revision>
  </page>
</mediawiki>
""",
    )

    assert parse.process(file, "fr")


def test_parse_redirected_word(tmp_path: Path) -> None:
    file = save(
        tmp_path,
        """\
<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/" xml:lang="fr">
  <page>
    <title>abkhaserene</title>
    <ns>0</ns>
    <id>24608</id>
    <redirect title="abkhaserne" />
    <revision>
        <id>123263</id>
        <parentid>123256</parentid>
        <timestamp>2013-12-10T16:41:03Z</timestamp>
        <contributor>
          <username>Alice</username>
          <id>42</id>
        </contributor>
        <model>wikitext</model>
        <format>text/x-wiki</format>
        <text bytes="23" sha1="5azntpng4wtt8cmcqz845vsdh69gk8u" xml:space="preserve">#REDIRECT[[abkhaserne]]</text>
        <sha1>5azntpng4wtt8cmcqz845vsdh69gk8u</sha1>
    </revision>
  </page>
</mediawiki>
""",
    )

    assert parse.process(file, "fr")


def test_parse_word_without_wikicode(tmp_path: Path) -> None:
    file = save(
        tmp_path,
        """\
<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/" xml:lang="fr">
  <page>
    <title>MediaWiki</title>
    <ns>8</ns>
    <id>12</id>
    <revision>
        <id>403956</id>
        <parentid>33016</parentid>
        <timestamp>2006-02-13T09:08:31Z</timestamp>
        <contributor>
        <username>Bob</username>
            <id>-42</id>
            </contributor>
        <comment>changement de titre pour meilleur référencement dans les moteurs de recherche</comment>
        <model>wikitext</model>
        <format>text/x-wiki</format>
        <sha1>40helna9646ffk0utvwm8bkdlzi1eck</sha1>
    </revision>
  </page>
</mediawiki>
""",
    )

    assert not parse.process(file, "fr")


def test_parse_word_without_wikicode_2(tmp_path: Path) -> None:
    file = save(
        tmp_path,
        """\
<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/" xml:lang="fr">
  <page>
    <title>MediaWiki</title>
    <ns>8</ns>
    <id>12</id>
    <revision>
        <id>403956</id>
        <parentid>33016</parentid>
        <timestamp>2006-02-13T09:08:31Z</timestamp>
        <contributor>
        <username>Bob</username>
            <id>-42</id>
            </contributor>
        <comment>changement de titre pour meilleur référencement dans les moteurs de recherche</comment>
        <model>wikitext</model>
        <format>text/x-wiki</format>
        <text bytes="0" sha1="40helna9646ffk0utvwm8bkdlzi1eck" />
        <sha1>40helna9646ffk0utvwm8bkdlzi1eck</sha1>
    </revision>
  </page>
</mediawiki>
""",
    )

    assert not parse.process(file, "fr")


def test_parse_word_with_colons(tmp_path: Path) -> None:
    file = save(
        tmp_path,
        """\
<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/" xml:lang="fr">
  <page>
    <title>MediaWiki:Sitetitle</title>
    <ns>8</ns>
    <id>12</id>
    <revision>
        <id>403956</id>
        <parentid>33016</parentid>
        <timestamp>2006-02-13T09:08:31Z</timestamp>
        <contributor>
        <username>Bob</username>
        <id>-42</id>
        </contributor>
        <comment>changement de titre pour meilleur référencement dans les moteurs de recherche</comment>
        <model>wikitext</model>
        <format>text/x-wiki</format>
        <text bytes="46" xml:space="preserve">{{voir|Cunnilingus}}

== {{langue|fr}} ==
=== {{S|nom|fr}} ===
{{fr-inv|ky.ni.lɛ̃.gys|sp=1}}
[[Fichier:Édouard-Henri Avril (23).jpg|thumb|Un '''cunnilingus''']]
'''cunnilingus''' {{pron|ky.ni.lɛ̃.ɡys|fr}} {{m}}, {{sp}}
# {{sexe|fr}} [[excitation|Excitation]] [[buccal]]e des [[organe]]s [[génitaux]] [[féminins]].</text>
        <sha1>40helna9646ffk0utvwm8bkdlzi1eck</sha1>
    </revision>
  </page>
</mediawiki>
""",
    )

    assert not parse.process(file, "fr")


def test_parse_word_with_templates_lowercased(tmp_path: Path) -> None:
    file = save(
        tmp_path,
        """\
<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/" xml:lang="fr">
  <page>
    <title>restaurang</title>
    <ns>0</ns>
    <id>5156</id>
    <revision>
      <id>3874635</id>
      <parentid>3872233</parentid>
      <timestamp>2023-01-04T18:58:03Z</timestamp>
      <contributor>
        <username>Frodlekis</username>
        <id>762</id>
      </contributor>
      <comment>+he: [[מִסְעָדָה]] (assisterat)</comment>
      <origin>3874635</origin>
      <model>wikitext</model>
      <format>text/x-wiki</format>
      <text bytes="2778" sha1="7k86wfuvisuff9jk6ogymzuk5dgtjfq" xml:space="preserve">{{wikipedia}}

==Svenska==
===Substantiv===
{{sv-subst-n-er}}
'''restaurang'''
*{{uttal|sv|enkel=,rest(a)u’rang|ipa=ˌrɛst.(a)ɵˈraŋ}}
#[[inrättning]] där man [[köpa|köper]] [[mat]] som man sedan [[äta|äter]] på plats
#:{{varianter|[[restaurant]] ''(ålderdomlig stavning)''}}
#:{{sammansättningar|[[dansrestaurang]], [[fiskrestaurang]], [[gourmetrestaurang]], [[hamburgerrestaurang]], [[kinarestaurang]], [[lunchrestaurang]], [[personalrestaurang]], [[restaurangbesök]], [[restaurangbesökare]], [[restaurangbransch]], [[restaurangchef]], [[restauranggäst]], [[restaurangkedja]], [[restaurangkök]], [[restaurangnota]], [[restaurangskola]], [[restaurangsorl]], [[restaurangvagn]], [[restaurangägare]], [[snabbmatsrestaurang]], [[sushirestaurang]]}}
#:{{etymologi|Sedan 1865 av {{härledning|sv|fr|restaurant}} med samma betydelse, presensparticip av ''[[restaurer]]'' (”återlagra”), av {{härledning|sv|la|restaurare}}. Stavningen ''restaurang'' är belagd sedan 1889. Stavningen {{?|stavningen?!}} och uttalet ''resturang'' är mycket vanligt sen 1970-talet.}}
</text>
      <sha1>7k86wfuvisuff9jk6ogymzuk5dgtjfq</sha1>
    </revision>
  </page>
</mediawiki>
""",
    )

    assert parse.process(file, "sv")


@pytest.mark.parametrize(
    "locale, lang_src, lang_dst",
    [
        ("fr", "fr", "fr"),
        ("fro", "fr", "fro"),
        ("fr:fro", "fr", "fro"),
        ("fr:it", "fr", "it"),
        ("it:fr", "it", "fr"),
    ],
)
def test_sublang(locale: str, lang_src: str, lang_dst: str, tmp_path: Path) -> None:
    snapshot = "20250401"
    pages = Path(f"pages-{snapshot}.xml")
    words: dict[str, str] = {}

    with patch.dict("os.environ", {"CWD": str(tmp_path)}):
        source_dir = parse.get_source_dir(lang_src)
        assert source_dir == tmp_path / "data" / lang_src

        output_file = parse.get_output_file(source_dir, snapshot)
        assert output_file == source_dir / f"pages-{snapshot}.sqlite"

        with (
            patch.object(parse, "get_source_dir") as mocked_gsd,
            patch.object(parse, "get_latest_xml_file") as mocked_glxf,
            patch.object(parse, "process") as mocked_p,
        ):
            mocked_glxf.return_value = pages
            mocked_gsd.return_value = source_dir
            mocked_p.return_value = words

            parse.main(locale)
            mocked_gsd.assert_called_once_with(lang_src)
            mocked_glxf.assert_called_once_with(source_dir)
            mocked_p.assert_called_once_with(pages, locale)


@pytest.mark.parametrize(
    "locale, body, expected",
    [
        (
            "bg",
            """{{-bg-}}{{Съществително нарицателно име
| ID = неологизъм
| ЗНАЧЕНИЕ = ''езикозн.'' Дума или израз, създаден за обозначаване на ново понятие или за даване на ново наименование на вече съществуващо явление.
| РОД = м
| ТИП = 11
| ЕТИМОЛОГИЯ = От гр. νέος „нов“ + λόγος „дума“.
| ИЗРАЗИ = 
| ПРЕВОД1 =
* албански: {{п|sq|}}
* английски: {{п|en|neologism}}
* арабски: {{п|ar|}}
* арменски: {{п|hy|}}
* африкаанс: {{п|af|}}
* баски: {{п|eu|}}
* белоруски: {{п|be|}}
* бретонски: {{п|br|}}
* виетнамски: {{п|vi|}}
* грузински: {{п|ka|}}
* гръцки: {{п|el|νεολογισμός}}
* датски: {{п|da|}}
* есперанто: {{п|eo|}}
* естонски: {{п|et|}}
* иврит: {{п|he|}}
* индонезийски: {{п|id|}}
* интерлингва: {{п|ia|}}
* ирландски: {{п|ga|}}
* исландски: {{п|is|}}
* испански: {{п|es|}}
* италиански: {{п|it|}}
* каталонски: {{п|ca|}}
* китайски: {{п|zh|}}
* корейски: {{п|ko|}}
* корнийски: {{п|kw|}}
* латвийски: {{п|lv|}}
* латински: {{п|la|}}
* литовски: {{п|lt|}}
* люксембургски: {{п|lb|}}
* малайски: {{п|ms|}}
| ПРЕВОД2 =
* маори: {{п|mi|}}
* немски: {{п|de|}}
* норвежки: {{п|no|}}
* персийски: {{п|fa|}}
* полски: {{п|pl|}}
* португалски: {{п|pt|}}
* румънски: {{п|ro|}}
* руски: {{п|ru|неологизм}}
* самоански: {{п|sm|}}
* сингалски: {{п|si|}}
* словашки: {{п|sk|}}
* словенски: {{п|sl|}}
* сръбски: {{п|sr|}}
* тагалог: {{п|tl|}}
* тайландски: {{п|th|}}
* турски: {{п|tr|}}
* украински: {{п|uk|}}
* унгарски: {{п|hu|}}
* урду: {{п|ur|}}
* фински: {{п|fi|}}
* френски: {{п|fr|néologisme}}
* фрисийски: {{п|fy|}}
* хавайски: {{п|haw|}}
* хинди: {{п|hi|}}
* холандски: {{п|nl|}}
* хърватски: {{п|hr|}}
* чешки: {{п|cs|}}
* шведски: {{п|sv|}}
* шотландски: {{п|sco|}}
* японски: {{п|ja|}}
| СИНОНИМИ = 
| СРОДНИ ДУМИ = 
| ПРОИЗВОДНИ ДУМИ = 
| ДРУГИ = 
}}
=== Източници ===
# [https://ibl.bas.bg/rbe/lang/bg/неологизъм неологизъм] в РБЕ на ИБЕ
""",
            """={{-bg-}}=
==съществително нарицателно име==
# ''езикозн.'' Дума или израз, създаден за обозначаване на ново понятие или за даване на ново наименование на вече съществуващо явление.
===род===
м
===етимология===
От гр. νέος „нов“ + λόγος „дума“.
===превод1===
* албански: {{п|sq|}}
* английски: {{п|en|neologism}}
* арабски: {{п|ar|}}
* арменски: {{п|hy|}}
* африкаанс: {{п|af|}}
* баски: {{п|eu|}}
* белоруски: {{п|be|}}
* бретонски: {{п|br|}}
* виетнамски: {{п|vi|}}
* грузински: {{п|ka|}}
* гръцки: {{п|el|νεολογισμός}}
* датски: {{п|da|}}
* есперанто: {{п|eo|}}
* естонски: {{п|et|}}
* иврит: {{п|he|}}
* индонезийски: {{п|id|}}
* интерлингва: {{п|ia|}}
* ирландски: {{п|ga|}}
* исландски: {{п|is|}}
* испански: {{п|es|}}
* италиански: {{п|it|}}
* каталонски: {{п|ca|}}
* китайски: {{п|zh|}}
* корейски: {{п|ko|}}
* корнийски: {{п|kw|}}
* латвийски: {{п|lv|}}
* латински: {{п|la|}}
* литовски: {{п|lt|}}
* люксембургски: {{п|lb|}}
* малайски: {{п|ms|}}
===превод2===
* маори: {{п|mi|}}
* немски: {{п|de|}}
* норвежки: {{п|no|}}
* персийски: {{п|fa|}}
* полски: {{п|pl|}}
* португалски: {{п|pt|}}
* румънски: {{п|ro|}}
* руски: {{п|ru|неологизм}}
* самоански: {{п|sm|}}
* сингалски: {{п|si|}}
* словашки: {{п|sk|}}
* словенски: {{п|sl|}}
* сръбски: {{п|sr|}}
* тагалог: {{п|tl|}}
* тайландски: {{п|th|}}
* турски: {{п|tr|}}
* украински: {{п|uk|}}
* унгарски: {{п|hu|}}
* урду: {{п|ur|}}
* фински: {{п|fi|}}
* френски: {{п|fr|néologisme}}
* фрисийски: {{п|fy|}}
* хавайски: {{п|haw|}}
* хинди: {{п|hi|}}
* холандски: {{п|nl|}}
* хърватски: {{п|hr|}}
* чешки: {{п|cs|}}
* шведски: {{п|sv|}}
* шотландски: {{п|sco|}}
* японски: {{п|ja|}}
=== Източници ===
# [https://ibl.bas.bg/rbe/lang/bg/неологизъм неологизъм] в РБЕ на ИБЕ""",
        ),
        (
            "bg",
            """{{-bg-}}
[[Файл:IPA Unicode 0x0061.svg|дясно|мини|Малкият вариант на латинската луква '''a''']]

=== Буква ===
# Първата буква от албанската азбука.

{{Conjunction|
  ID = a
| ЕЗИК = bg
| ЗНАЧЕНИЕ = '''a'''
# [[или]]
# [[там]]
| МФА = {{МФА|/a/|bg}}
| АУДИО =
| ЕТИМОЛОГИЯ =
| ИЗРАЗИ =
| ДРУГИ = 
}}

{{ Particle|
  ID = a
| ЕЗИК = bg
| ЗНАЧЕНИЕ = '''a'''
# [[вероятно]]
# [[дали]]
| МФА = 
| АУДИО =
| ЕТИМОЛОГИЯ = 
| ИЗРАЗИ = 
| ДРУГИ = 
}}""",
            """={{-bg-}}=
[[Файл:IPA Unicode 0x0061.svg|дясно|мини|Малкият вариант на латинската луква '''a''']]
=== Буква ===
# Първата буква от албанската азбука.
==conjunction==
'''a'''
# [[или]]
# [[там]]
===мфа===
{{МФА|/a/|bg}}
==particle==
'''a'''
# [[вероятно]]
# [[дали]]""",
        ),
        (
            "bg",
            """{{-bg-}}
{{en-Глагол|
  ID = паса
| ЗНАЧЕНИЕ =
# ''Значението на думата все още не е въведено. Можете да го добавите, както и да попълните част от останалата липсваща информация, като щракнете на '''редактиране'''.''
| ТИП = 145a
| ВИД = несвършен вид
| КЛАС = ?
| ЕТИМОЛОГИЯ = 
| ИЗРАЗИ = 
| СИНОНИМИ = [[изпасвам]], [[опасвам]]
| СРОДНИ ДУМИ = 
| ПРОИЗВОДНИ ДУМИ = 
| ДРУГИ = 
}}{{Форма|
  ID = паса
| ЧАСТ НА РЕЧТА = 
| ВИД = 
| ОСНОВНА ФОРМА = пас
}}
""",
            """={{-bg-}}=
==глагол==
# ''Значението на думата все още не е въведено. Можете да го добавите, както и да попълните част от останалата липсваща информация, като щракнете на '''редактиране'''.''
===вид===
несвършен вид
===клас===
?
===синоними===
[[изпасвам]], [[опасвам]]
{{Форма|
  ID = паса
| ЧАСТ НА РЕЧТА = 
| ВИД = 
| ОСНОВНА ФОРМА = пас
}}""",
        ),
    ],
)
def test_preprocess(locale: str, body: str, expected: str) -> None:
    processed = parse.preprocess(locale, "", body)
    print(processed)
    assert processed == expected


@pytest.mark.parametrize(
    "element, expected",
    [
        (
            '<title>Modèle:ex &quot;1&quot;</title>\n<revision>\n<text xml:space="preserve">body</text>',
            ('Modèle:ex "1"', 10, "body", None),
        ),
        (
            '<title>Modèle:ex &quot;2&quot;</title>\n<redirect title="Modèle:ex &quot;1&quot;" />\n<revision>',
            ('Modèle:ex "2"', 10, None, 'Modèle:ex "1"'),
        ),
        (
            '<title>Modèle:ex 3</title>\n<redirect title="Modèle:ex &#039;1&#039;" />\n<revision>',
            ("Modèle:ex 3", 10, None, "Modèle:ex '1'"),
        ),
    ],
)
def test_handle_matcher_unescapes_titles(element: str, expected: tuple[str, int, str | None, str | None]) -> None:
    with patch.object(context, "new_page") as new_page, pytest.raises(parse.MatcherHasMatched):
        parse.handle_matcher(parse.get_title(element), "Modèle:", element, 10)
    new_page.assert_called_once_with(*expected)


@pytest.mark.parametrize(
    "element",
    [
        # Another namespace
        '<title>Module:ex</title>\n<revision>\n<text xml:space="preserve">body</text>',
        # Only the namespace, no name
        '<title>Modèle:</title>\n<revision>\n<text xml:space="preserve">body</text>',
        # The namespace is not at the start of the title
        '<title>ex Modèle:1</title>\n<revision>\n<text xml:space="preserve">body</text>',
        # No title
        '<revision>\n<text xml:space="preserve">body</text>',
    ],
)
def test_handle_matcher_no_match(element: str) -> None:
    with patch.object(context, "new_page") as new_page:
        parse.handle_matcher(parse.get_title(element), "Modèle:", element, 10)
    new_page.assert_not_called()


def test_cache_exclusions(tmp_path: Path) -> None:
    db = tmp_path / "pages-20201217.sqlite"
    with patch.object(context, "init_interwiki_map", Mock()):
        ctx = context.Context(db, "en", db_already_setup=False)
    for title, namespace_id, body, redirect_to in [
        # Using the current word
        ("Module:title", 828, "return {show = function() return mw.title.getCurrentTitle().text end}", None),
        ("Template:word", 10, "{{PAGENAME}}", None),
        # Using them, at any depth
        ("Module:caller", 828, 'local title = require("Module:title")\nreturn {show = title.show}', None),
        ("Template:invoke", 10, "{{#invoke:caller|show}}", None),
        ("Template:caller", 10, "({{Template:invoke}}, {{word}})", None),
        ("Template:redirect", 10, None, "Template:caller"),
        # Not using them
        ("Module:static", 828, "return {show = function() return 'static' end}", None),
        ("Module:namespace", 828, "return {show = function() return mw.title.getCurrentTitle().nsText end}", None),
        ("Template:static", 10, "{{#invoke:static|show}} {{#invoke:namespace|show}} {{wordy}}", None),
        ("Template:docs", 10, "static<noinclude>{{word}} <!-- {{PAGENAME}} --></noinclude>", None),
        ("Template:only", 10, "{{word}}<onlyinclude>static</onlyinclude>", None),
        ("Template:category", 10, "static[[Category:Foo{{#if:{{{1|}}}|/{{{1}}}}}|{{PAGENAME}}]]", None),
    ]:
        ctx.new_page(title, namespace_id, body, redirect_to)
    ctx.set_cache_exclusions()
    ctx.close()

    ctx = context.Context(db, "en")
    excluded = {(828, "title"), (828, "caller"), (10, "word"), (10, "invoke"), (10, "caller"), (10, "redirect")}
    assert excluded <= ctx._cache_exclusions
    cached = {(828, "static"), (828, "namespace"), (10, "static"), (10, "docs"), (10, "only"), (10, "category")}
    assert cached.isdisjoint(ctx._cache_exclusions)
    assert ctx._uses_current_word("{{#invoke:caller|show}}")
    assert ctx._uses_current_word("{{template:redirect}}")
    assert not ctx._uses_current_word("{{#invoke:static|show}}")
    assert not ctx._uses_current_word("{{static}}")
    ctx.close()


# The regexes `get_redirect()` and `get_text()` replace, to check they give the same results
OLD_RE_REDIRECT = re.compile(r'<redirect title="([^"]++)" />').search
OLD_RE_TEXT = re.compile(r"(?s)<text[^>]*+>(.*?)</text>").search
ELEMENTS = [
    # Usual page
    '<title>a</title>\n<revision>\n<text bytes="4" xml:space="preserve">body\nmore</text>\n</revision>',
    # Redirection
    '<title>a</title>\n<redirect title="b &amp; c" />\n<revision>\n<text bytes="1">#R</text>',
    # Redirection after `<revision`: ignored
    '<title>a</title>\n<revision>\n<redirect title="b" />\n<text>x</text>',
    # No `<revision`
    '<title>a</title>\n<redirect title="b" />',
    # Empty redirection target, or not properly closed
    '<title>a</title>\n<redirect title="" />\n<revision>',
    '<title>a</title>\n<redirect title="b">\n<revision>',
    # A first broken tag, then a valid one
    '<title>a</title>\n<redirect title="b"/>\n<redirect title="c" />\n<revision>',
    # Empty text, self-closing text, no text, unclosed text
    '<title>a</title>\n<revision>\n<text bytes="0" xml:space="preserve"></text>',
    '<title>a</title>\n<revision>\n<text bytes="0" />\n</revision>',
    "<title>a</title>\n<revision>\n</revision>",
    '<title>a</title>\n<revision>\n<text xml:space="preserve">body',
    # No attribute on the text tag
    "<title>a</title>\n<revision>\n<text>body</text>",
]


@pytest.mark.parametrize("element", ELEMENTS)
def test_get_redirect_same_as_regex(element: str) -> None:
    old = OLD_RE_REDIRECT(element, endpos=element.find("<revision"))
    assert parse.get_redirect(element) == (old[1] if old else None)


@pytest.mark.parametrize("element", ELEMENTS)
def test_get_text_same_as_regex(element: str) -> None:
    old = OLD_RE_TEXT(element, pos=element.find("<text"))
    assert parse.get_text(element) == (old[1] if old else None)
