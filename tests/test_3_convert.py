import gzip
import os
import platform
import re
import shutil
import struct
import subprocess
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import mobi
import pytest
from marisa_trie import Trie

from wikidict import constants, convert, utils
from wikidict.constants import ASSET_CHECKSUM_ALGO
from wikidict.converters import dictorg
from wikidict.stubs import Variants, Word, Words

# Fake dumps are created: work in a copy of the test fixtures, never in the real `data` folder
pytestmark = pytest.mark.sandbox

WORDS = {
    "empty": Word(),
    "foo": Word(["pron"], ["etyl"], {"Noun": ["def 1", ["sdef 1"]]}),
    "foos": Word(
        ["pron"],
        ["etyl"],
        {"Noun": ["def 1", ["sdef 1", ["ssdef 1"]]]},
        ["baz"],
    ),
    "baz": Word(["pron"], ["etyl"], {"Noun": ["def 1", ["sdef 1"]]}, ["foobar"]),
    "empty1": Word(variants=["foo"]),
    "empty2": Word(variants=["empty1"]),
    "Multiple Etymologies": Word(["pron"], ["etyl 1", ["setyl 1"]], {"Noun|m": ["def 1", ["sdef 1"]]}),
    "Multiple Etymology": Word(["pron0"], ["etyl0"], {"Noun": ["def 0"]}, ["Multiple Etymologies"]),
    "GIF": Word(
        ["pron"],
        ["etyl"],
        {
            "Noun": [
                (
                    '<img style="height:100%;max-height:0.8em;width:auto;vertical-align:bottom"'
                    ' src="data:image/gif;base64,R0lGODdhNwAZAIEAAAAAAP///wAAAAAAACwAAAAANwAZAE'
                    "AIwwADCAwAAMDAgwgTKlzIUKDBgwUZFnw4cGLDihEvOjSYseFEigQtLhSpsaNGiSdTQgS5kiVG"
                    "lwhJeuRoMuHHkDBH1pT4cKdKmSpjUjT50efGnEWTsuxo9KbQnC1TFp051KhNpUid8tR6EijPkC"
                    "V3en2J9erLoBjRXl1qVS1amTWn6oSK1WfGpnjDQo1q1Wvbs125PgX5l6zctW1JFgas96/FxYwv"
                    'RnQsODHkyXuPDt5aVihYt5pBr9woGrJktmpNfxUYEAA7"/>'
                )
            ]
        },
        ["gif"],
    ),
}


def check_dicthtml(file: Path) -> None:
    expected_files = [
        "11.html",
        constants.ZIP_WORDS_COUNT,
        constants.ZIP_WORDS_SNAPSHOT,
        "aa.html",
        "ac.html",
        "ba.html",
        "bo.html",
        "co.html",
        "de.html",
        "dj.html",
        "du.html",
        "ef.html",
        "em.html",
        "en.html",
        "ge.html",
        "gr.html",
        "ic.html",
        "ko.html",
        "mi.html",
        "mu.html",
        "na.html",
        "pi.html",
        "pr.html",
        "prefix_exceptions",
        "ra.html",
        "sa.html",
        "si.html",
        "sl.html",
        "te.html",
        "ve.html",
        "words",
        "ép.html",
        "œc.html",
        "πa.html",
    ]
    expected_trie_keys = [
        "-aux",
        "-eresse",
        "42",
        "5E",
        "Bogotanais",
        "DES",
        "Slovène",
        "a",
        "accueil",
        "acrologie",
        "barbe à papa",
        "base",
        "bath",
        "chacune",
        "colligeait",
        "colliger",
        "corollaires",
        "corps portant",
        "djed",
        "dubitatif",
        "effluve",
        "employer",
        "en",
        "encyclopædie",
        "geler",
        "greffier",
        "gèlent",
        "ich",
        "koro",
        "minute",
        "minuter",
        "minutes",
        "mutiner",
        "naguère",
        "pinyin",
        "précepte",
        "rance",
        "sapristi",
        "silicone",
        "suis",
        "tests-definitions",
        "venoient",
        "éperon",
        "œcuménique",
        "π",
    ]
    expected_prefix_exceptions = [
        "a\tav",
        "gèlent\tge",
        "suis\têt",
    ]

    with ZipFile(file) as fh:
        assert fh.comment.decode(encoding="utf-8") == f"© reader.dict 2020–{datetime.now(tz=UTC).year}"

        assert sorted(fh.namelist()) == expected_files

        # testfile returns the name of the first corrupt file, or None
        errors = fh.testzip()
        assert errors is None

        # Check the trie
        trie = Trie()
        trie.map(fh.read("words"))
        assert sorted(trie.keys()) == expected_trie_keys

        # Check prefix_exceptions
        trie = Trie()
        trie.map(fh.read("prefix_exceptions"))
        assert sorted(trie.keys()) == expected_prefix_exceptions

        # Check gzip-compressed files
        for fname in fh.namelist():
            if not fname.endswith(".html"):
                continue
            content = gzip.decompress(fh.read(fname))
            assert content.decode("utf-8")


def check_dictorg(file: Path) -> None:

    def b64_decode(encoded: str) -> int:
        value = 0
        for char in encoded:
            value = (value << 6) + dictorg.B64_LIST.index(char)
        return value

    with ZipFile(file) as fh:
        assert sorted(fh.namelist()) == [
            "reader.dict-fr.dict.dz",
            "reader.dict-fr.index",
        ]

        # testfile returns the name of the first corrupt file, or None
        errors = fh.testzip()
        assert errors is None

        data = gzip.decompress(fh.read("reader.dict-fr.dict.dz"))
        index = fh.read("reader.dict-fr.index").decode(encoding="utf-8").splitlines()

    headwords = []
    for line in index:
        parts = line.split("\t")
        assert len(parts) == 3
        headword, b64_offset, b64_size = parts
        offset = b64_decode(b64_offset)
        size = b64_decode(b64_size)

        assert offset >= 0
        assert size > 0
        assert offset + size <= len(data)

        chunk = data[offset : offset + size].decode("utf-8")
        assert chunk.endswith("\n")
        headwords.append(headword)

    assert headwords == sorted(headwords, key=dictorg.sort_df_key)
    assert "00-database-short" in headwords
    assert "00-database-url" in headwords
    assert "00-database-info" in headwords


def check_mobi(file: Path, tmp_dir: Path) -> None:
    mobi_file = "reader.dict-fr.mobi"
    with ZipFile(file) as fh:
        assert fh.testzip() is None
        fh.extract(mobi_file, tmp_dir)
    tempdir, _ = mobi.extract(str(tmp_dir / mobi_file))
    files = sorted(path.relative_to(tempdir).as_posix() for path in Path(tempdir).glob("**/*"))
    expected_files = [
        "HDImages",
        "mobi7",
        "mobi7/Images",
        "mobi7/Images/cover00009.png",
        "mobi7/Images/image00010.gif",  # extracted from a data: URL
        "mobi7/book.html",
        "mobi7/content.opf",
        "mobi7/toc.ncx",
    ]
    try:
        assert files == expected_files
    finally:
        shutil.rmtree(tempdir)


def check_stardict(file: Path, tmp_dir: Path) -> None:
    expected_files = [
        "reader.dict-fr.dict.dz",
        "reader.dict-fr.idx",
        "reader.dict-fr.ifo",
        "reader.dict-fr.syn",
    ]
    expected_ifo_lines = [
        "StarDict's dict ifo file",
        "version=3.0.0",
        "bookname=reader.dict FR",
        "wordcount=39",
        "idxfilesize=619",
        "author=reader.dict",
        "website=https://www.reader-dict.com",
        f"description=Clean, optimized dictionary generated from Wiktionary data.<br>Contains 44 entries with etymologies.<br><br>© reader.dict 2020–{datetime.now(tz=UTC).year}",
        "date=2020-12-17",
        "sametypesequence=h",
        "synwordcount=5",
    ]
    with ZipFile(file) as fh:
        assert sorted(fh.namelist()) == expected_files

        # testfile returns the name of the first corrupt file, or None
        errors = fh.testzip()
        assert errors is None

        ifo = fh.read("reader.dict-fr.ifo").decode()
        assert ifo.splitlines() == expected_ifo_lines

    # Check file conformity
    if platform.system() != "Linux":
        return

    output_dir = tmp_dir / "contents"
    with ZipFile(file) as fh:
        fh.extractall(path=output_dir)
    result = subprocess.run(
        ["/usr/lib/stardict-tools/stardict-verify", output_dir],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        check=False,
    )
    output = result.stdout
    print(output)
    assert "warning" not in output
    assert "error" not in output
    assert "Verification result: success" in output
    assert "Verification result: OK" in output

    # This is a reliable way to ensure variants are properly handled
    xml_file = tmp_dir / "output.xml"
    subprocess.check_call(["/usr/lib/stardict-tools/stardict-bin2text", output_dir / "reader.dict-fr.ifo", xml_file])
    reference_xml = Path(os.environ["CWD"]) / "data" / "fr" / "stardict-xml.ref"
    assert xml_file.read_text() == reference_xml.read_text().replace("{year}", str(datetime.now(tz=UTC).year))


def read_stardict(file: Path) -> tuple[list[tuple[str, str]], dict[str, list[int]]]:
    """Return the words with their article, and the variants with the number of their words."""
    with ZipFile(file) as fh:
        idx = fh.read("reader.dict-fr.idx")
        syn = fh.read("reader.dict-fr.syn")
        data = gzip.decompress(fh.read("reader.dict-fr.dict.dz"))
    words, pos = [], 0
    while pos < len(idx):
        end = idx.index(b"\0", pos)
        offset, size = struct.unpack(">II", idx[end + 1 : end + 9])
        words.append((idx[pos:end].decode(), data[offset : offset + size].decode()))
        pos = end + 9
    variants: dict[str, list[int]] = {}
    pos = 0
    while pos < len(syn):
        end = syn.index(b"\0", pos)
        variants.setdefault(syn[pos:end].decode(), []).append(struct.unpack(">I", syn[end + 1 : end + 5])[0])
        pos = end + 5
    return words, variants


def check_stardict_nosyn(file: Path, stardict_file: Path, tmp_dir: Path) -> None:
    expected_files = [
        "reader.dict-fr.dict.dz",
        "reader.dict-fr.idx",
        "reader.dict-fr.ifo",
    ]
    expected_ifo_lines = [
        "StarDict's dict ifo file",
        "version=3.0.0",
        "bookname=reader.dict FR",
        "wordcount=42",
        "idxfilesize=670",
        "author=reader.dict",
        "website=https://www.reader-dict.com",
        f"description=Clean, optimized dictionary generated from Wiktionary data.<br>Contains 42 entries with etymologies.<br><br>© reader.dict 2020–{datetime.now(tz=UTC).year}",
        "date=2020-12-17",
        "sametypesequence=h",
    ]
    with ZipFile(file) as fh:
        assert sorted(fh.namelist()) == expected_files
        assert fh.testzip() is None
        assert fh.read("reader.dict-fr.ifo").decode().splitlines() == expected_ifo_lines

    # Each word and variant of the StarDict file shows the same articles, its own one first
    words, variants = read_stardict(stardict_file)
    numbers = {word: number for number, (word, _) in enumerate(words)}
    expected = {}
    for spelling in {*numbers, *variants}:
        shown = ([numbers[spelling]] if spelling in numbers else []) + sorted(variants.get(spelling, []))
        expected[spelling] = "<hr>".join(f"<b>{words[n][0]}</b> {words[n][1]}" for n in shown)
    assert read_stardict_nosyn(file) == expected

    # Check file conformity
    if platform.system() != "Linux":
        return

    output_dir = tmp_dir / "contents-nosyn"
    with ZipFile(file) as fh:
        fh.extractall(path=output_dir)
    result = subprocess.run(
        ["/usr/lib/stardict-tools/stardict-verify", output_dir],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        check=False,
    )
    output = result.stdout
    print(output)
    assert "error" not in output
    assert "Verification result: success" in output
    # Entries showing the same articles point to the same data block, and stardict-verify reports it as
    # an unreferenced block with a negative size: "(10741, 4294966985)". Any other warning is a problem.
    for line in output.splitlines():
        if line.startswith("[warning]") and "unreferenced data blocks" not in line:
            assert int(line.rsplit(", ", 1)[1].rstrip(")")) >= 2**31, line


def test_simple(tmp_path: Path) -> None:
    setup_logging_original = utils.setup_logging

    def setup_logging(*args: str, **kwargs: str) -> None:
        setup_logging_original("fr", "fr", folder=tmp_path)

    log_file = tmp_path / "fr" / "fr.log"
    with patch.object(utils, "setup_logging", setup_logging):
        assert convert.main("fr") == 0

    # Check for all dictionary files
    output_dir = Path(os.environ["CWD"]) / "data" / "fr" / "fr" / "output"

    count = 0
    for file in [
        "dict-fr-fr{etym}.df.bz2",  # DictFile bz2
        "dicthtml-fr-fr{etym}.zip",  # DictHTML
        "dictorg-fr-fr{etym}.zip",  # DICT.org
        "dict-fr-fr{etym}.mobi.zip",  # Mobi
        "dict-fr-fr{etym}.zip",  # StarDict
        "dict-fr-fr{etym}-nosyn.zip",  # StarDict without .syn
    ]:
        for etym in ["", "-noetym"]:
            fname = file.format(etym=etym)
            assert (output_dir / fname).is_file()
            assert (output_dir / f"{fname}.{ASSET_CHECKSUM_ALGO}").is_file()
            count += 2

    assert count == 24

    check_dicthtml(output_dir / "dicthtml-fr-fr.zip")
    check_dictorg(output_dir / "dictorg-fr-fr.zip")
    check_stardict(output_dir / "dict-fr-fr.zip", tmp_path)
    check_stardict_nosyn(output_dir / "dict-fr-fr-nosyn.zip", output_dir / "dict-fr-fr.zip", tmp_path)
    check_mobi(output_dir / "dict-fr-fr.mobi.zip", tmp_path)

    # More Mobi checks
    log_records = log_file.read_text()
    print(log_records)
    assert "Encoding 43 unique lookup terms" in log_records
    assert "MOBI check: 18 P0 checks passed, 0 P1 warnings" in log_records

    shutil.rmtree(tmp_path, ignore_errors=True)


def test_no_json_file() -> None:
    with patch.object(convert, "get_latest_json_file", return_value=None):
        assert convert.main("fr") == 1


@pytest.mark.parametrize(
    "formatter, filename, include_etymology",
    [
        (convert.DictFileFormat, "dict-fr-fr.df.bz2", True),
        (convert.DictFileFormat, "dict-fr-fr-noetym.df.bz2", False),
        (convert.DictHtmlFormat, "dicthtml-fr-fr.zip", True),
        (convert.DictHtmlFormat, "dicthtml-fr-fr-noetym.zip", False),
        (convert.DictOrgFormat, "dictorg-fr-fr.zip", True),
        (convert.DictOrgFormat, "dictorg-fr-fr-noetym.zip", False),
        (convert.MobiFormat, "dict-fr-fr.mobi.zip", True),
        (convert.MobiFormat, "dict-fr-fr-noetym.mobi.zip", False),
        (convert.StarDictFormat, "dict-fr-fr.zip", True),
        (convert.StarDictFormat, "dict-fr-fr-noetym.zip", False),
        (convert.StarDictNoSynFormat, "dict-fr-fr-nosyn.zip", True),
        (convert.StarDictNoSynFormat, "dict-fr-fr-noetym-nosyn.zip", False),
    ],
)
def test_generate_primary_dict(formatter: type[convert.BaseFormat], filename: str, include_etymology: bool) -> None:
    output_dir = Path(os.environ["CWD"]) / "data" / "fr" / "fr"
    variants = convert.make_variants(WORDS)
    convert.run_formatter(
        formatter,
        "fr",
        output_dir,
        WORDS,
        variants,
        "20201218",
        include_etymology=include_etymology,
    )

    assert (output_dir / filename).is_file()


@pytest.mark.parametrize(
    "formatter, filename, include_etymology",
    [
        (convert.DictOrgFormat, "dictorg-fr-fr.zip", True),
        (convert.DictOrgFormat, "dictorg-fr-fr-noetym.zip", False),
        (convert.StarDictFormat, "dict-fr-fr.zip", True),
        (convert.StarDictFormat, "dict-fr-fr-noetym.zip", False),
        (convert.StarDictNoSynFormat, "dict-fr-fr-nosyn.zip", True),
        (convert.StarDictNoSynFormat, "dict-fr-fr-noetym-nosyn.zip", False),
    ],
)
def test_generate_secondary_dict(formatter: type[convert.BaseFormat], filename: str, include_etymology: bool) -> None:
    output_dir = Path(os.environ["CWD"]) / "data" / "fr" / "fr"
    convert.run_formatter(
        formatter,
        "fr",
        output_dir,
        {},
        {},
        "20201218",
        include_etymology=include_etymology,
    )
    assert (output_dir / filename).is_file()


FORMATTED_WORD_KOBO = """\
<w><p><a name="Multiple Etymologies" /><b>Multiple Etymologies</b> pron<br/><br/><b>Noun</b> <i>m</i><ol><li>def 1</li><ol style="list-style-type:lower-alpha"><li>sdef 1</li></ol></ol><p>etyl 1</p><ol><li>setyl 1</li></ol><br/></p><var><variant name="multiple etymology"/></var></w>
"""
FORMATTED_WORD_KOBO_NO_ETYMOLOGY = """\
<w><p><a name="Multiple Etymologies" /><b>Multiple Etymologies</b> pron<br/><br/><b>Noun</b> <i>m</i><ol><li>def 1</li><ol style="list-style-type:lower-alpha"><li>sdef 1</li></ol></ol></p><var><variant name="multiple etymology"/></var></w>
"""
FORMATTED_WORD_DICTFILE = """\
@ Multiple Etymologies
: pron
& Multiple Etymology
<html><p><b>Noun</b> <i>m</i></p><ol><li>def 1</li><ol style="list-style-type:lower-alpha"><li>sdef 1</li></ol></ol><p>etyl 1</p><ol><li>setyl 1</li></ol><br/>\


"""
FORMATTED_WORD_DICTFILE_NO_ETYMOLOGY = """\
@ Multiple Etymologies
: pron
& Multiple Etymology
<html><p><b>Noun</b> <i>m</i></p><ol><li>def 1</li><ol style="list-style-type:lower-alpha"><li>sdef 1</li></ol></ol>\


"""
FORMATTED_WORD_JSONVOLUME_NO_ETYMOLOGY = """"""


@pytest.mark.parametrize(
    "formatter, include_etymology, expected",
    [
        pytest.param(convert.DictHtmlFormat, True, FORMATTED_WORD_KOBO, id="kobo"),
        pytest.param(convert.DictHtmlFormat, False, FORMATTED_WORD_KOBO_NO_ETYMOLOGY, id="kobo-noetym"),
        pytest.param(convert.DictFileFormat, True, FORMATTED_WORD_DICTFILE, id="df"),
        pytest.param(convert.DictFileFormat, False, FORMATTED_WORD_DICTFILE_NO_ETYMOLOGY, id="df-noetym"),
        pytest.param(convert.JSONVolumeFormat, True, FORMATTED_WORD_JSONVOLUME_NO_ETYMOLOGY, id="jsonvolume"),
    ],
)
def test_word_rendering(
    formatter: type[convert.BaseFormat],
    include_etymology: bool,
    expected: str,
) -> None:
    output_dir = Path(os.environ["CWD"]) / "data" / "fr" / "fr"
    cls = formatter(
        "fr",
        output_dir,
        WORDS,
        convert.make_variants(WORDS),
        "20221212",
        include_etymology=include_etymology,
    )

    content = next(cls.handle_word("Multiple Etymologies", WORDS))
    assert content == expected


VARIANTS_FR = {
    "estre": Word(pronunciations=["\\ɛtʁ\\"], definitions={"Verbe": ["Définition de 'estre'."]}),
    "être": Word(pronunciations=["\\ɛtʁ\\"], definitions={"Verbe": ["Définition de 'être'."]}),
    "suis": Word(pronunciations=["\\sɥi\\"], variants=["suivre", "être", "estre"]),
    "suivre": Word(pronunciations=["\\sɥivʁ\\"], definitions={"Verbe": ["Définition de 'suivre'."]}),
}
VARIANTS_FR_2 = deepcopy(VARIANTS_FR)
VARIANTS_FR_2["suis"].definitions["Nom"] = ["Définition de 'suis'."]
VARIANTS_FR_3 = {
    "loches": Word(variants=["loche", "locher"]),
    "loche": Word(definitions={"Nom": ["Définitions de 'loche'."]}, variants=["locher"]),
    "locher": Word(definitions={"Verbe": ["Définitions de 'locher'."]}),
    "Loches": Word(definitions={"Nom Propre": ["Définitions de 'Loches'."]}),
}
VARIANTS_FR_4 = {
    "devoir": Word(definitions={"Verbe": ["Définition de 'devoir'."]}, reverse_variants=["se devoir à"]),
}
VARIANTS_ES = {
    "gastadan": Word(variants=["gastada"]),
    "gastada": Word(variants=["gastado"]),
    "gastado": Word(variants=["gastar"]),
    "gastar": Word(definitions={"Verb": ["Definition of 'gastar'."]}),
}
VARIANTS_ES_2 = {
    "-foba": Word(variants=["-fobo"]),
    "-fobas": Word(variants=["-foba", "-fobo"]),
    "-fobo": Word(definitions={"Suffix": ["-phobe", "-phobic"]}),
}
VARIANTS_JA = {
    "あい": Word(definitions={"動詞": ["「あう」の連用形。"]}),
}
VARIANTS_RU = {
    "ФСБ": Word(definitions={"Значение": ["Definition of 'ФСБ'."]}),
}


@pytest.mark.parametrize(
    "words, expected",
    [
        pytest.param(VARIANTS_FR, {"suivre": {"suis"}, "estre": {"suis"}, "être": {"suis"}}, id="FR"),
        pytest.param(VARIANTS_FR_2, {"suivre": {"suis"}, "être": {"suis"}, "estre": {"suis"}}, id="FR-2"),
        pytest.param(VARIANTS_FR_3, {"loche": {"loches"}, "locher": {"loche", "loches"}}, id="FR-3"),
        pytest.param(VARIANTS_FR_4, {"devoir": {"se devoir à"}}, id="FR-4"),
        pytest.param(VARIANTS_ES, {"gastada": {"gastadan"}, "gastado": {"gastada"}, "gastar": {"gastado"}}, id="ES"),
        pytest.param(VARIANTS_ES_2, {"-foba": {"-fobas"}, "-fobo": {"-foba", "-fobas"}}, id="ES-2"),
        pytest.param(VARIANTS_RU, {}, id="RU"),
    ],
)
def test_make_variants(words: Words, expected: dict[str, set[str]]) -> None:
    assert convert.make_variants(words) == expected


@pytest.mark.parametrize(
    "locale, words, word, expected",
    [
        pytest.param(
            "es",
            VARIANTS_ES,
            "gastadan|gastada|gastado|gastar",
            """\
@ gastar
& gastada
& gastado
<html><p><b>Verb</b></p><ol><li>Definition of 'gastar'.</li></ol>

""",
            id="variants with empty variant level 1",
        ),
        pytest.param(
            "es",
            VARIANTS_ES_2,
            "-foba|-fobas|-fobo",
            """\
@ -fobo
& -foba
& -fobas
<html><p><b>Suffix</b></p><ol><li>-phobe</li><li>-phobic</li></ol>

""",
            id="variants duplicates",
        ),
        pytest.param(
            "fr",
            VARIANTS_FR,
            "estre|être|suis|suivre",
            """\
@ estre
: \\ɛtʁ\\
& suis
<html><p><b>Verbe</b></p><ol><li>Définition de 'estre'.</li></ol>


@ être
: \\ɛtʁ\\
& suis
<html><p><b>Verbe</b></p><ol><li>Définition de 'être'.</li></ol>



@ suivre
: \\sɥivʁ\\
& suis
<html><p><b>Verbe</b></p><ol><li>Définition de 'suivre'.</li></ol>

""",
            id="variants with different prefix without definition",
        ),
        pytest.param(
            "fr",
            VARIANTS_FR_2,
            "estre|être|suis|suivre",
            """\
@ estre
: \\ɛtʁ\\
& suis
<html><p><b>Verbe</b></p><ol><li>Définition de 'estre'.</li></ol>


@ être
: \\ɛtʁ\\
& suis
<html><p><b>Verbe</b></p><ol><li>Définition de 'être'.</li></ol>


@ suis
: \\sɥi\\
<html><p><b>Nom</b></p><ol><li>Définition de 'suis'.</li></ol>


@ suivre
: \\sɥivʁ\\
& suis
<html><p><b>Verbe</b></p><ol><li>Définition de 'suivre'.</li></ol>

""",
            id="variants with different prefix with definition",
        ),
        pytest.param(
            "fr",
            VARIANTS_FR_4,
            "devoir",
            """\
@ devoir
& se devoir à
<html><p><b>Verbe</b></p><ol><li>Définition de 'devoir'.</li></ol>

""",
            id="variants from inexistant reverse variants",
        ),
    ],
)
def test_df_format(locale: str, words: Words, word: str, expected: str, tmp_path: Path) -> None:
    variants = convert.make_variants(words)
    formatter = convert.DictFileFormat(locale, tmp_path, words, variants, "20250323")

    output = ["\n".join(formatter.handle_word(w, words)) for w in word.split("|")]
    assert "\n".join(output).lstrip() == expected


@pytest.mark.parametrize(
    "locale, words, word, expected",
    [
        pytest.param(
            "es",
            VARIANTS_ES,
            "gastadan|gastada|gastado|gastar",
            """\
<w><p><a name="gastar" /><b>gastar</b><br/><br/><b>Verb</b><ol><li>Definition of 'gastar'.</li></ol></p><var><variant name="gastada"/><variant name="gastado"/></var></w>
""",
            id="variants with empty variant level 1",
        ),
        pytest.param(
            "es",
            VARIANTS_ES_2,
            "-foba|-fobas|-fobo",
            """\
<w><p><a name="-fobo" /><b>-fobo</b><br/><br/><b>Suffix</b><ol><li>-phobe</li><li>-phobic</li></ol></p><var><variant name="-foba"/><variant name="-fobas"/></var></w>
""",
            id="variants duplicates",
        ),
        pytest.param(
            "fr",
            VARIANTS_FR,
            "estre|être|suis|suivre",
            """\
<w><p><a name="estre" /><b>estre</b> \\ɛtʁ\\<br/><br/><b>Verbe</b><ol><li>Définition de 'estre'.</li></ol></p><var><variant name="suis"/></var></w>

<w><p><a name="être" /><b>être</b> \\ɛtʁ\\<br/><br/><b>Verbe</b><ol><li>Définition de 'être'.</li></ol></p><var><variant name="suis"/></var></w>


<w><p><a name="suivre" /><b>suivre</b> \\sɥivʁ\\<br/><br/><b>Verbe</b><ol><li>Définition de 'suivre'.</li></ol></p><var><variant name="suis"/></var></w>
""",
            id="variants with different prefix without definition",
        ),
        pytest.param(
            "fr",
            VARIANTS_FR_2,
            "estre|être|suis|suivre",
            """\
<w><p><a name="estre" /><b>estre</b> \\ɛtʁ\\<br/><br/><b>Verbe</b><ol><li>Définition de 'estre'.</li></ol></p><var><variant name="suis"/></var></w>

<w><p><a name="être" /><b>être</b> \\ɛtʁ\\<br/><br/><b>Verbe</b><ol><li>Définition de 'être'.</li></ol></p><var><variant name="suis"/></var></w>

<w><p><a name="suis" /><b>suis</b> \\sɥi\\<br/><br/><b>Nom</b><ol><li>Définition de 'suis'.</li></ol></p></w>

<w><p><a name="suivre" /><b>suivre</b> \\sɥivʁ\\<br/><br/><b>Verbe</b><ol><li>Définition de 'suivre'.</li></ol></p><var><variant name="suis"/></var></w>
""",
            id="variants with different prefix with definition",
        ),
        pytest.param(
            "fr",
            VARIANTS_FR_3,
            "Loches",
            """\
<w><p><a name="Loches" /><b>Loches</b><br/><br/><b>Nom Propre</b><ol><li>Définitions de 'Loches'.</li></ol></p><var><variant name="loches"/></var></w>
""",
            id="variants from lowercased word (issue #2579)",
        ),
        pytest.param(
            "fr",
            VARIANTS_FR_4,
            "devoir",
            """\
<w><p><a name="devoir" /><b>devoir</b><br/><br/><b>Verbe</b><ol><li>Définition de 'devoir'.</li></ol></p><var><variant name="se devoir à"/></var></w>
""",
            id="variants from inexistant reverse variants",
        ),
        pytest.param(
            "ja",
            VARIANTS_JA,
            "あい",
            """\
<w><p><a name="アイ" /><b>あい</b><br/><br/><b>動詞</b><ol><li>「あう」の連用形。</li></ol></p></w>
""",
            id="Japanese hiragana",
        ),
    ],
)
def test_kobo_format(locale: str, words: Words, word: str, expected: str, tmp_path: Path) -> None:
    variants = convert.make_variants(words)
    formatter = convert.DictHtmlFormat(locale, tmp_path, words, variants, "20250322")

    output = ["\n".join(formatter.handle_word(w, words)) for w in word.split("|")]
    assert "\n".join(output).lstrip() == expected


@pytest.mark.parametrize(
    "locale, words, word, expected",
    [
        pytest.param(
            "ru",
            VARIANTS_RU,
            "ФСБ",
            """\
<idx:entry scriptable="yes" spell="yes">
<idx:orth>ФСБ
<idx:infl>
<idx:iform value="фсб" exact="yes" />
</idx:infl>
</idx:orth>
<br/><p><b>Значение</b></p><ol><li>Definition of 'ФСБ'.</li></ol>
</idx:entry>
<hr/>\
""",
            id="RU: variants from uppercase-only word (issue #2623)",
        ),
    ],
)
def test_kindle_format(locale: str, words: Words, word: str, expected: str, tmp_path: Path) -> None:
    variants = convert.make_variants(words)
    formatter = convert.MobiFormat(locale, tmp_path, words, variants, "20260122")

    output = ["\n".join(formatter.handle_word(w, words)) for w in word.split("|")]
    assert "\n".join(output).lstrip() == expected


@pytest.mark.parametrize("formatter", [convert.DictFileFormat, convert.DictHtmlFormat, convert.MobiFormat])
def test_blank_words_and_variants(formatter: type[convert.BaseFormat], tmp_path: Path) -> None:
    words = {
        "\x85": Word(definitions={"Ký Hiệu": ["Definition of U+0085."]}),
        "foo": Word(definitions={"Nom": ["Definition of 'foo'."]}, reverse_variants=["", "\x85", "foos"]),
    }
    fmt = formatter("fr", tmp_path, words, convert.make_variants(words), "20261201")

    assert not list(fmt.handle_word("\x85", words))
    assert "".join(fmt.handle_word("foo", words)).count("foos") == 1
    assert fmt.words_count == 1
    assert fmt.variants_count == 1


def read_stardict_nosyn(file: Path) -> dict[str, str]:
    """Return the article shown for each entry of the .idx file."""
    with ZipFile(file) as fh:
        idx = fh.read("reader.dict-fr.idx")
        data = gzip.decompress(fh.read("reader.dict-fr.dict.dz"))
    articles, pos = {}, 0
    while pos < len(idx):
        end = idx.index(b"\0", pos)
        offset, size = struct.unpack(">II", idx[end + 1 : end + 9])
        articles[idx[pos:end].decode()] = data[offset : offset + size].decode()
        pos = end + 9
    return articles


@pytest.mark.parametrize(
    "words, expected",
    [
        pytest.param(
            VARIANTS_FR,
            {
                "estre": ["estre"],
                "suis": ["estre", "suivre", "être"],
                "suivre": ["suivre"],
                "être": ["être"],
            },
            id="variant of several words",
        ),
        pytest.param(
            VARIANTS_FR_2,
            {
                "estre": ["estre"],
                "suis": ["suis", "estre", "suivre", "être"],
                "suivre": ["suivre"],
                "être": ["être"],
            },
            id="variant being a word too",
        ),
        pytest.param(
            VARIANTS_ES,
            {
                "gastada": ["gastar"],
                "gastado": ["gastar"],
                "gastar": ["gastar"],
            },
            id="variant of a variant",
        ),
    ],
)
def test_stardict_nosyn_format(words: Words, expected: dict[str, list[str]], tmp_path: Path) -> None:
    convert.run_formatter(convert.StarDictNoSynFormat, "fr", tmp_path, words, convert.make_variants(words), "20251105")
    file = tmp_path / "dict-fr-fr-nosyn.zip"
    with ZipFile(file) as fh:
        assert sorted(fh.namelist()) == ["reader.dict-fr.dict.dz", "reader.dict-fr.idx", "reader.dict-fr.ifo"]

    # Entries are sorted, and the articles shown for each one start with their word
    articles = read_stardict_nosyn(file)
    assert list(articles) == sorted(articles, key=lambda s: (s.encode().lower(), s.encode()))
    shown = {entry: re.findall(r"(?:^|<hr>)<b>([^<]+)</b> ", article) for entry, article in articles.items()}
    assert shown == expected


def test_kindle_images(tmp_path: Path) -> None:
    # Kindle does not support data: URLs (#2781)
    formatter = convert.MobiFormat("fr", tmp_path, WORDS, convert.make_variants(WORDS), "20260122")
    html = next(formatter.handle_word("GIF", WORDS))
    assert "data:" not in html
    (name,) = formatter.images
    assert f'src="images/{name}"' in html
    assert (formatter.images_dir / name).read_bytes().startswith(b"GIF")
    manifest = [f'<item id="image_{name.split(".")[0]}" href="images/{name}" media-type="image/gif"/>']
    assert formatter.manifest_items == manifest

    # The same image is saved once
    next(formatter.handle_word("GIF", WORDS))
    assert len(formatter.images) == 1
    assert formatter.manifest_items == manifest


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
    pages = Path(f"data-{snapshot}.json")
    words: Words = {}
    variants: Variants = {}

    with (
        patch.dict("os.environ", {"CWD": str(tmp_path)}),
        patch.object(convert, "get_latest_json_file") as mocked_gljf,
        patch.object(convert, "load") as mocked_l,
        patch.object(convert, "make_variants") as mocked_mv,
        patch.object(convert, "distribute_workload") as mocked_dw,
    ):
        mocked_gljf.return_value = pages
        mocked_l.return_value = words
        mocked_mv.return_value = variants
        source_dir = tmp_path / "data" / lang_dst / lang_src

        convert.main(locale)
        mocked_gljf.assert_called_once_with(source_dir)
        mocked_l.assert_called_once_with(pages)
        mocked_mv.assert_called_once_with(words)

        args = (source_dir / "output", snapshot, locale, words, variants)
        for include_etymology in [False, True]:
            mocked_dw.assert_any_call(
                set(convert.FORMATTERS.values()),
                *args,
                include_etymology=include_etymology,
                sequential=False,
            )
        assert mocked_dw.call_count == 2


@pytest.mark.parametrize("format", list(convert.FORMATTERS.keys()))
def test_format(format: str) -> None:
    formatter = convert.get_formatters(format)
    assert formatter == {convert.FORMATTERS[format]}


@pytest.mark.parametrize("format", ["", "all"])
def test_format_all(format: str) -> None:
    assert convert.get_formatters(format) == set(convert.FORMATTERS.values())


def test_format_unknown() -> None:
    assert not convert.get_formatters("unknown")


def test_distribute_workload_raises_formatter_error(tmp_path: Path) -> None:
    class BrokenFormat(convert.StarDictFormat):
        def process(self) -> None:
            self.dict_file_h.close()
            self.idx_file_h.close()
            raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        convert.distribute_workload({BrokenFormat}, tmp_path, "20201218", "fr", {}, {})
