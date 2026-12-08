import logging
from pathlib import Path
from unittest.mock import patch

import pytest

from wikidict import context, gen_dict


@pytest.fixture(scope="module", autouse=True)
def setup_lua_ctx() -> None:
    with patch.dict("os.environ", {"CWD": str(Path(context.__file__).parent.parent)}):
        assert context.reset("fr")


@pytest.mark.webtest
@pytest.mark.parametrize(
    "locale, words",
    [
        ("fr", "logiciel"),  # Single word
        ("fr", "base,logiciel"),  # Multiple words
        ("fr", "cercle unité"),  # Accentued word + space
        ("fr:fr", "logiciel"),  # Sublang falsy
        ("fr:it", "glielo"),  # Another lang
    ],
)
def test_gen_dict(locale: str, words: str, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    # `setup_logging()` would remove the handler that captures the logs, the Kindling output included
    with patch("wikidict.utils.setup_logging"):
        for format in ["dictfile", "dicthtml", "dictorg", "jsonvolume", "mobi", "stardict"]:
            if locale == "fr:it" and format == "mobi":
                # The dictionary is empty: the "it" sections are not found in the FR Wiktionary,
                # and Kindling refuses to build a dictionary without any entry
                with caplog.at_level(logging.INFO, logger="wikidict.converters.mobi"), pytest.raises(AssertionError):
                    gen_dict.main(locale, words, tmp_path, format=format)
                assert "Dictionary builds must contain at least one <idx:entry> element" in caplog.text
                continue

            assert gen_dict.main(locale, words, tmp_path, format=format) == 0
