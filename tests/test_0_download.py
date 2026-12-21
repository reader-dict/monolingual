import os
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import responses
from requests import Response
from requests.exceptions import ChunkedEncodingError

from wikidict import download
from wikidict.constants import BASE_URL, DUMP_URL

# Fake dumps are created: work in a copy of the test fixtures, never in the real `data` folder
pytestmark = pytest.mark.sandbox

WIKTIONARY_INDEX = """<html>
<head><title>Index of /frwiktionary/</title></head>
<body bgcolor="white">
<h1>Index of /frwiktionary/</h1><hr><pre><a href="../">../</a>
<a href="20191120/">20191120/</a>                                          02-Jan-2020 01:29                   -
<a href="20191201/">20191201/</a>                                          21-Jan-2020 01:36                   -
<a href="20191220/">20191220/</a>                                          02-Feb-2020 01:28                   -
<a href="20200101/">20200101/</a>                                          21-Feb-2020 01:38                   -
<a href="20200120/">20200120/</a>                                          02-Mar-2020 01:28                   -
<a href="20200201/">20200201/</a>                                          02-Apr-2020 01:36                   -
<a href="20200220/">20200220/</a>                                          24-Feb-2020 17:32                   -
<a href="20200301/">20200301/</a>                                          09-Mar-2020 03:42                   -
<a href="20200514/">20200514/</a>                                          17-Apr-2020 15:20                   -
<a href="latest/">latest/</a>                                              17-Apr-2020 15:20                   -
</pre><hr></body>
</html>
"""
DUMPS = sorted(re.findall(r'href="(\d+)/"', WIKTIONARY_INDEX))


def cleanup(folder: Path) -> None:
    for file in folder.glob("pages-*.xml"):
        file.unlink()
    for file in folder.glob("pages-*.xml.bz2"):
        file.unlink()


@responses.activate
def test_simple(craft_data: Callable[[str], bytes]) -> None:
    """It should download the Wiktionary dump file, and keep it compressed."""

    output_dir = Path(os.environ["CWD"]) / "data" / "fr"

    dump = DUMPS[-1]
    assert dump == "20200514"
    pages_xml = output_dir / f"pages-{dump}.xml"
    pages_bz2 = output_dir / f"pages-{dump}.xml.bz2"

    # Clean-up before we start
    cleanup(output_dir)

    # List of requests responses to falsify:
    #   - fetch_snapshots()
    #   - fetch_pages()
    responses.add(responses.GET, BASE_URL.format(locale="fr"), body=WIKTIONARY_INDEX)
    responses.add(responses.GET, DUMP_URL.format(locale="fr", snapshot=dump), body=craft_data("fr"))

    assert download.main("fr") == 0
    assert not pages_xml.is_file()
    assert pages_bz2.is_file()


@responses.activate
def test_download_already_done(craft_data: Callable[[str], bytes]) -> None:
    """It should not download again a processed Wiktionary dump."""

    output_dir = Path(os.environ["CWD"]) / "data" / "fr"

    dump = DUMPS[-1]
    assert dump == "20200514"
    pages_xml = output_dir / f"pages-{dump}.xml"
    pages_bz2 = output_dir / f"pages-{dump}.xml.bz2"

    # The BZ2 file was already downloaded
    pages_bz2.write_bytes(craft_data("fr"))

    # List of requests responses to falsify:
    #   - fetch_snapshots()
    responses.add(responses.GET, BASE_URL.format(locale="fr"), body=WIKTIONARY_INDEX)

    assert download.main("fr") == 0
    assert not pages_xml.is_file()
    assert pages_bz2.is_file()


@responses.activate
def test_download_interrupted(craft_data: Callable[[str], bytes]) -> None:
    """An interrupted download should not leave a dump that would be taken as complete by the next run."""

    output_dir = Path(os.environ["CWD"]) / "data" / "fr"

    dump = DUMPS[-1]
    pages_bz2 = output_dir / f"pages-{dump}.xml.bz2"

    # Clean-up before we start
    cleanup(output_dir)

    # List of requests responses to falsify:
    #   - fetch_snapshots() and fetch_pages(), twice
    for _ in range(2):
        responses.add(responses.GET, BASE_URL.format(locale="fr"), body=WIKTIONARY_INDEX)
        responses.add(responses.GET, DUMP_URL.format(locale="fr", snapshot=dump), body=craft_data("fr"))

    # The connection is lost while downloading the dump
    iter_content = Response.iter_content

    def interrupted_iter_content(self: Response, *args: Any, **kwargs: Any) -> Iterator[bytes]:
        if not self.url.endswith(".bz2"):
            yield from iter_content(self, *args, **kwargs)
            return
        yield b"BZh"
        raise ChunkedEncodingError

    with patch.object(Response, "iter_content", interrupted_iter_content), pytest.raises(ChunkedEncodingError):
        download.main("fr")
    assert not pages_bz2.is_file()

    # The next run downloads the dump again
    assert download.main("fr") == 0
    assert pages_bz2.read_bytes() == craft_data("fr")


@responses.activate
def test_ongoing_dump(craft_data: Callable[[str], bytes]) -> None:
    """When a dump is not finished on the Wiktionary side, the previous dump should be used until a valid one is found."""

    output_dir = Path(os.environ["CWD"]) / "data" / "fr"
    expected_dump = DUMPS[-3]
    assert expected_dump == "20200220"

    # Clean-up before we start
    cleanup(output_dir)

    # List of requests responses to falsify:
    #   - fetch_snapshots()
    #   - fetch_pages() for 20200514, 20200301, and 20200220
    responses.add(responses.GET, BASE_URL.format(locale="fr"), body=WIKTIONARY_INDEX)
    for dump in DUMPS[:-3:-1]:
        responses.add(responses.GET, DUMP_URL.format(locale="fr", snapshot=dump), status=404)
    responses.add(responses.GET, DUMP_URL.format(locale="fr", snapshot=expected_dump), body=craft_data("fr"))

    # Start the whole process
    assert download.main("fr") == 0

    # Check files
    for dump in DUMPS:
        page_xml = output_dir / f"pages-{dump}.xml"
        page_bz2 = output_dir / f"pages-{dump}.xml.bz2"
        assert not page_xml.is_file()
        if dump == expected_dump:
            assert page_bz2.is_file()
        else:
            assert not page_bz2.is_file()


@responses.activate
def test_no_dump_found(craft_data: Callable[[str], bytes]) -> None:
    output_dir = Path(os.environ["CWD"]) / "data" / "fr"

    # Clean-up before we start
    cleanup(output_dir)

    # List of requests responses to falsify:
    #   - fetch_snapshots()
    #   - fetch_pages() for all dumps
    responses.add(responses.GET, BASE_URL.format(locale="fr"), body=WIKTIONARY_INDEX)
    for dump in DUMPS:
        responses.add(responses.GET, DUMP_URL.format(locale="fr", snapshot=dump), status=404)

    assert download.main("fr") == 1
    for dump in DUMPS:
        assert not (output_dir / f"pages-{dump}.xml").is_file()
        assert not (output_dir / f"pages-{dump}.xml.bz2").is_file()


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
    pages_compressed = Path(f"pages-{snapshot}.xml.bz2")

    with patch.dict("os.environ", {"CWD": str(tmp_path), "FORCE_SNAPSHOT": snapshot}):
        assert download.fetch_snapshots(lang_src) == [snapshot]

        output_compressed = download.get_output_file_compressed(lang_src, snapshot)
        assert output_compressed == tmp_path / "data" / lang_src / pages_compressed

        with (
            patch.object(download, "get_output_file_compressed") as mocked_gofc,
            patch.object(download, "fetch_pages") as mocked_fp,
        ):
            mocked_gofc.return_value = pages_compressed

            download.main(locale)
            mocked_gofc.assert_called_once_with(lang_src, snapshot)
            mocked_fp.assert_called_once_with(snapshot, lang_src, pages_compressed)
