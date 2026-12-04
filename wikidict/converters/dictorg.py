"""
Source: https://github.com/jgoerzen/dictdlib
"""

import shutil
import string
import zipfile
from operator import itemgetter
from typing import Any

from jinja2 import Template

from wikidict.converters import BaseFormat, dictzip
from wikidict.converters.stardict import TEMPLATE

B64_LIST = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
VALID_DICT_CHARS = set(string.ascii_letters + string.digits + " \t")
URL_HEADWORD = "00-database-url"
SHORT_HEADWORD = "00-database-short"
INFO_HEADWORD = "00-database-info"

_REMOVE_CHARS = "".join(
    chr(code) for code in range(0x110000) if chr(code) not in VALID_DICT_CHARS and not (0xD800 <= code <= 0xDFFF)
)
_STRIP_TABLE = str.maketrans("", "", _REMOVE_CHARS)
del _REMOVE_CHARS


def b64_encode(val: int) -> str:
    parts: list[str] = []
    start_found = False
    b64 = B64_LIST
    for shift in (30, 24, 18, 12, 6, 0):
        part = (val >> shift) & 63
        if not start_found and not part:
            continue
        start_found = True
        parts.append(b64[part])
    return "".join(parts) if parts else b64[0]


def sort_df_key(value: str) -> tuple[str, str]:
    upper = value.upper()
    return (upper.translate(_STRIP_TABLE), upper)


class DictOrgFormat(BaseFormat):
    """Save the data into a DICT.org file (dictd)."""

    target_format = "dictorg"
    final_file = "dictorg-{lang_src}-{lang_dst}{etym_suffix}.zip"
    template = TEMPLATE

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

        self.tmp_dir = self.output_dir / self.target_format
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

        stem = self.title().lower().replace(" ", "-")
        self.dict_file = self.tmp_dir / f"{stem}.dict"
        self.dict_file_h = self.dict_file.open(mode="wb")

        self.index_entries: list[tuple[str, int, int]] = []

    def _add_meta_entry(self, headword: str, content: str) -> None:
        offset = self.dict_file_h.tell()
        size = self.dict_file_h.write(f"{headword}\n{content}\n".encode())
        self.index_entries.append((headword, offset, size))

    def set_url(self, url: str) -> None:
        self._add_meta_entry(URL_HEADWORD, f"     {url}")

    def set_short_name(self, shortname: str) -> None:
        self._add_meta_entry(SHORT_HEADWORD, f"     {shortname}")

    def set_long_info(self, longinfo: str) -> None:
        self._add_meta_entry(INFO_HEADWORD, longinfo)

    def write_metadata(self) -> None:
        description = (
            "Clean, optimized dictionary generated from Wiktionary data.\n"
            f"Contains {self.words_count + self.variants_count:,} entries "
            f"with{'' if self.include_etymology else 'out'} etymologies.\n\n"
            f"{self.description}"
        )
        self.set_short_name(self.title())
        self.set_url(self.website)
        self.set_long_info(description)

    def render_word(self, template: Template, **kwargs: Any) -> str:
        rendered = super().render_word(template, **kwargs).strip().encode("utf-8") + b"\n"
        offset = self.dict_file_h.tell()
        size = self.dict_file_h.write(rendered)
        self.index_entries.append((kwargs["word"], offset, size))
        self.index_entries.extend((variant, offset, size) for variant in kwargs["variants"])
        return ""

    def process(self) -> None:
        words = self.words
        handle_word = self.handle_word
        for word in sorted(words):
            for _ in handle_word(word, words):
                pass

        self.write_metadata()

        index_file = self.dict_file.with_suffix(".index")
        self.dict_file_h.close()
        self.dict_file = dictzip(self.dict_file)

        encode_b64 = b64_encode
        key_fn = sort_df_key
        decorated = [
            (key_fn(headword), f"{headword}\t{encode_b64(offset)}\t{encode_b64(size)}")
            for headword, offset, size in self.index_entries
        ]
        self.index_entries.clear()

        decorated.sort(key=itemgetter(0))
        sorted_lines = [line for _, line in decorated]
        del decorated

        chunk_size = 100_000
        with index_file.open(mode="w", encoding="utf-8") as fh:
            for i in range(0, len(sorted_lines), chunk_size):
                fh.write("\n".join(sorted_lines[i : i + chunk_size]) + "\n")
        del sorted_lines

        file = self.dictionary_file(self.final_file)
        with zipfile.ZipFile(file, mode="w", compression=zipfile.ZIP_DEFLATED) as fh:
            fh.write(self.dict_file, arcname=self.dict_file.name)
            fh.write(index_file, arcname=index_file.name)

        self.summary(file)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
