import bz2
import shutil
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

from wikidict import context
from wikidict.parse import preprocess

# The test fixtures: words to parse (`LOCALE/WORD.wiki`), and the expected results.
# The real dumps are in the `data` folder at the root, as for the CLI: tests and doctests use them by default.
TESTS_DATA = Path(__file__).parent / "data"


@pytest.fixture(scope="session")
def sandbox(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of the test fixtures, shared by the tests that create fake dumps (see the `sandbox` marker)."""
    folder = tmp_path_factory.mktemp("sandbox")
    shutil.copytree(TESTS_DATA, folder / "data")
    return folder


@pytest.fixture(autouse=True)
def use_sandbox(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    The tests marked with `sandbox` download, parse, and convert fake dumps: they run in the sandbox.
    They would delete or replace the real dumps of the `data` folder, or write into the test fixtures.
    """
    if request.node.get_closest_marker("sandbox"):
        monkeypatch.setenv("CWD", str(request.getfixturevalue("sandbox")))


def pytest_configure(config: pytest.Config) -> None:
    """
    Skip, rather than fail, the tests and doctests that need a dump that is not in the `data` folder.
    The dumps are too big for the CI: there, only the tests that do not need them run.
    """
    reset = context.reset

    def reset_or_skip(locale: str, *, db_already_setup: bool = True) -> bool:
        if not reset(locale, db_already_setup=db_already_setup):
            pytest.skip(f"No {locale!r} dump in the data folder: run `python -m wikidict {locale} --download --parse`")
        return True

    context.reset = reset_or_skip


XML = '<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/" xml:lang="{locale}">'
PAGE_XML = """
  <page>
    <title>{word}</title>
    <ns>0</ns>
    <id>1</id>
    <revision>
        <id>{revision}</id>
        <parentid>221</parentid>
        <timestamp>2020-04-17T14:21:12Z</timestamp>
        <contributor>
            <username>Alice</username>
            <id>42</id>
        </contributor>
        <comment>/**/</comment>
        <model>wikitext</model>
        <format>text/x-wiki</format>
        <text xml:space="preserve">{text}</text>
    </revision>
  </page>
"""


@pytest.fixture(scope="session")
def craft_data() -> Callable[[str], bytes]:
    def _craft_data(locale: str) -> bytes:
        data_dir = TESTS_DATA / locale
        content = XML.format(locale=locale)
        for file in sorted(data_dir.glob("*.wiki")):
            if file.stem == "vide":
                continue

            revision = 42
            text = escape(file.read_text(encoding="utf-8"))
            content += PAGE_XML.format(word=file.stem, revision=revision, text=text)

        content += "</mediawiki>"
        return bz2.compress(content.encode("utf-8"))

    return _craft_data


@pytest.fixture(scope="session")
def page() -> Callable[[str, str], str]:
    """Return the Wikicode of a word stored into "tests/data/LOCALE/WORD.wiki"."""

    def _page(word: str, locale: str) -> str:
        file = TESTS_DATA / locale / f"{word}.wiki"
        return preprocess(locale, word, file.read_text(encoding="utf-8"))

    return _page
