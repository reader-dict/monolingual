from __future__ import annotations

import base64
import hashlib
import re
import shutil
import subprocess
import uuid
import zipfile
from logging import getLogger
from typing import Any

from jinja2 import Template

from wikidict import constants
from wikidict.converters import BaseFormat
from wikidict.converters.stardict import TEMPLATE

GROUP_XHTML_TEMPLATE = """<?xml version="1.0" encoding="utf-8" standalone="no"?>
<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">
<html xmlns:idx="https://kindlegen.s3.amazonaws.com/AmazonKindlePublishingGuidelines.pdf"
      xmlns:mbp="https://kindlegen.s3.amazonaws.com/AmazonKindlePublishingGuidelines.pdf">
<head>
<meta content="text/html; charset=utf-8" http-equiv="Content-Type" />
</head>
<body>
<mbp:frameset>
{group_contents}
</mbp:frameset>
</body>
</html>
"""

ENTRY_TEMPLATE = """
<idx:entry scriptable="yes" spell="yes">
<idx:orth>{headword}{variants}
</idx:orth>
<br/>{definition}
</idx:entry>
<hr/>
""".strip()

INFL_TEMPLATE = """
<idx:infl>
{variants}
</idx:infl>
""".strip()

IFORM_TEMPLATE = """<idx:iform value="{variant}" exact="yes" />"""

# Images embedded in definitions (chemistry, hieroglyphs, maths)
DATA_URI = re.compile(r'src="data:image/(gif|jpeg|png);base64,([A-Za-z0-9+/=]++)"')

OPF_TEMPLATE = """
<?xml version="1.0" encoding="utf-8"?>
<package unique-identifier="uid">
<metadata>
<dc-metadata xmlns:dc="http://purl.org/metadata/dublin_core">
<dc:Title>{title}</dc:Title>
<dc:Language>{source_lang}</dc:Language>
<dc:Identifier id="uid">{identifier}</dc:Identifier>
<dc:Creator>{creator}</dc:Creator>
<dc:Rights>{copyright}</dc:Rights>
<dc:description>{description}</dc:description>
<dc:Subject BASICCode="REF008000">Dictionaries</dc:Subject>
</dc-metadata>
<meta name="cover" content="cover-image" />
<x-metadata>
<output encoding="utf-8"></output>
<DictionaryInLanguage>{source_lang}</DictionaryInLanguage>
<DictionaryOutLanguage>{target_lang}</DictionaryOutLanguage>
</x-metadata>
</metadata>
<manifest>
{manifest}
</manifest>
<spine>
{spine}
</spine>
</package>
""".strip()


log = getLogger(__name__)


class MobiFormat(BaseFormat):
    """Save the data into a MobiPocket file."""

    target_format = "mobi"
    final_file = "dict-{lang_src}-{lang_dst}{etym_suffix}.mobi.zip"
    template = TEMPLATE

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

        self.tmp_dir = self.output_dir / self.target_format
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.oebps_dir = self.tmp_dir / "OEBPS"
        self.oebps_dir.mkdir(exist_ok=True)
        self.images_dir = self.oebps_dir / "images"
        self.images_dir.mkdir(exist_ok=True)
        self.images: set[str] = set()

        self.max_file_size = 2**18
        self.uuid = uuid.uuid4().hex
        self.current_size = 0
        self.group_chunks: list[bytes] = []
        self.manifest_items: list[str] = []
        self.spine_items: list[str] = []
        self.file_index = 0

    def render_word(self, template: Template, **kwargs: Any) -> str:
        rendered = self.save_images(super().render_word(template, **kwargs))
        formatted = self.format_entry(kwargs["word"], rendered, kwargs["variants"])
        encoded = formatted.encode("utf-8")
        size = len(encoded)

        if self.current_size + size > self.max_file_size and self.group_chunks:
            self.save_xhtml_group()

        if self.group_chunks:
            self.group_chunks.append(b"\n" + encoded)
            self.current_size += size + 1
        else:
            self.group_chunks.append(encoded)
            self.current_size += size

        return formatted

    def save_images(self, html: str) -> str:
        """Kindle does not support data: URLs: the images have to be files of the book, listed in its manifest."""
        images = self.images
        images_dir = self.images_dir
        manifest_items = self.manifest_items

        def save(match: re.Match[str]) -> str:
            kind = match[1]
            data = base64.b64decode(match[2])
            digest = hashlib.sha256(data).hexdigest()[:16]
            ext = "jpg" if kind == "jpeg" else kind
            name = f"{digest}.{ext}"
            if name not in images:
                images.add(name)
                (images_dir / name).write_bytes(data)
                manifest_items.append(f'<item id="image_{digest}" href="images/{name}" media-type="image/{kind}"/>')
            return f'src="images/{name}"'

        return DATA_URI.sub(save, html)

    def save_xhtml_group(self) -> None:
        name = f"group_{self.file_index}.xhtml"
        file = self.oebps_dir / name
        body = b"".join(self.group_chunks).decode("utf-8")
        file.write_text(GROUP_XHTML_TEMPLATE.format(group_contents=body), encoding="utf-8")

        item_id = f"item_{self.file_index}"
        self.manifest_items.append(f'<item id="{item_id}" href="{name}" media-type="application/xhtml+xml"/>')
        self.spine_items.append(f'<itemref idref="{item_id}"/>')

        self.file_index += 1
        self.group_chunks.clear()
        self.current_size = 0

    def format_entry(self, word: str, definition: str, variants_list: list[str]) -> str:
        if variants_list:
            iforms = "\n".join(IFORM_TEMPLATE.format(variant=var) for var in variants_list)
            variants = "\n" + INFL_TEMPLATE.format(variants=iforms)
        else:
            variants = ""

        return ENTRY_TEMPLATE.format(headword=word, definition=definition, variants=variants)

    def process(self) -> None:
        words = self.words
        handle_word = self.handle_word
        for word in sorted(words):
            for _ in handle_word(word, words):
                pass

        if self.group_chunks:
            self.save_xhtml_group()

        shutil.copyfile(constants.COVER_FILE, self.oebps_dir / constants.COVER_FILE.name)
        self.manifest_items.append(
            f'<item id="cover-image" href="{constants.COVER_FILE.name}" media-type="image/png" properties="cover-image"/>'
        )

        opf_content = OPF_TEMPLATE.format(
            title=self.title(),
            source_lang=self.effective_lang_src(),
            target_lang=self.effective_lang_dst(),
            identifier=self.uuid,
            manifest="\n".join(self.manifest_items),
            spine="\n".join(self.spine_items),
            description=self.description_full("\n"),
            creator=constants.PROJECT,
            copyright=self.description,
        )
        self.manifest_items.clear()
        self.spine_items.clear()

        stem = self.title().lower().replace(" ", "-")
        if not self.include_etymology:
            stem += "-noetym"
        opf_path = self.oebps_dir / f"{stem}.opf"
        opf_path.write_text(opf_content, encoding="utf-8")

        mobi_file = opf_path.with_suffix(".mobi")
        process = subprocess.Popen(
            [
                constants.MOBIPOCKET_TOOL,
                opf_path.name,
                "-gen_ff_mobi7",
                "-dont_append_source",
                # "-c2",
                "--multi-entry",
                "-o",
                mobi_file.name,
            ],
            cwd=self.oebps_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        output, error = process.communicate()
        id_ = self.id()
        for line in output.decode(encoding="utf-8").splitlines():
            log.info("[%s] %s", id_, line)
        for line in error.decode(encoding="utf-8").splitlines():
            log.info("[%s] %s", id_, line)

        assert mobi_file.is_file()

        file = self.dictionary_file(self.final_file)
        with zipfile.ZipFile(file, mode="w", compression=zipfile.ZIP_DEFLATED) as fh:
            fh.write(mobi_file, arcname=mobi_file.name)

        self.summary(file)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
