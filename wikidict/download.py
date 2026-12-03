"""Retrieve Wiktionary data."""

from __future__ import annotations

import logging
import os
import re
from datetime import timedelta
from pathlib import Path
from time import monotonic

import indexed_bzip2
from requests.exceptions import HTTPError
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

from . import constants, utils

log = logging.getLogger(__name__)

DECOMPRESS_CHUNK_SIZE = 16 * 1024**2


def decompress(locale: str, file_in: Path, file_out: Path) -> None:
    """Decompress a BZ2 file."""
    msg = f"Uncompressing into {file_out}"
    log.info(msg)

    if file_out.is_file():
        return

    # The progress is based on the compressed data consumed, as the uncompressed size is unknown
    total_size = file_in.stat().st_size

    # Decompress into a temporary file first, so that an interrupted run does not leave
    # a truncated XML file that would be considered complete on the next run
    file_tmp = file_out.with_name(f"{file_out.name}.part")

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold blue]{task.description}"),
        BarColumn(complete_style="green", finished_style="bold green"),
        DownloadColumn(),
        TransferSpeedColumn(),
        TextColumn("•"),
        TimeRemainingColumn(),
        TextColumn("•"),
        TimeElapsedColumn(),
    ) as progress:
        task = progress.add_task(f"[cyan][{locale.upper()}] Decompressing dump", total=total_size)

        # Parallel decompression, much faster than the `bz2` module on multi-stream dumps
        with (
            indexed_bzip2.open(file_in, parallelization=os.cpu_count() or 1) as fr,
            file_tmp.open(mode="wb") as fw,
        ):
            reader = fr.raw.bz2reader
            while chunk := fr.read(DECOMPRESS_CHUNK_SIZE):
                fw.write(chunk)
                # `tell_compressed()` is a position in bits
                progress.update(task, completed=reader.tell_compressed() // 8)

        file_tmp.replace(file_out)

        # Final update to ensure we show 100%
        progress.update(
            task,
            completed=total_size,
            description=f"[magenta][{locale.upper()}] Decompressed dump [green]✓[/green]",
        )


def fetch_snapshots(locale: str) -> list[str]:
    """Fetch available snapshots.
    Return a list of sorted dates.
    """
    if forced_snapshot := os.environ.get("FORCE_SNAPSHOT"):
        return [forced_snapshot]

    with constants.SESSION.get(constants.BASE_URL.format(locale=locale)) as req:
        req.raise_for_status()
        return sorted(re.findall(r'href="(\d+)/"', req.text))


def fetch_pages(date: str, locale: str, output: Path) -> None:
    """Download all pages, current versions only.
    Return the path of the XML file BZ2 compressed.
    """
    if output.is_file():
        return

    url = constants.DUMP_URL.format(locale=locale, snapshot=date)
    with constants.SESSION.get(url, stream=True) as req:
        req.raise_for_status()

        # Ensure the folder exists
        output.parent.mkdir(exist_ok=True, parents=True)

        # Get total file size from headers
        total_size = int(req.headers.get("content-length", 0))

        # Create a rich progress bar
        with Progress(
            SpinnerColumn(),
            TextColumn("[bold blue]{task.description}"),
            BarColumn(complete_style="green", finished_style="bold green"),
            DownloadColumn(),
            TransferSpeedColumn(),
            TextColumn("•"),
            TimeRemainingColumn(),
            TextColumn("•"),
            TimeElapsedColumn(),
        ) as progress:
            task = progress.add_task(f"[cyan][{locale.upper()}] Downloading dump", total=total_size)

            with output.open(mode="wb") as fh:
                for chunk in req.iter_content(chunk_size=1024**2):
                    size = fh.write(chunk)
                    progress.update(task, advance=size)

            # Final update to ensure we show 100%
            progress.update(
                task,
                completed=total_size,
                description=f"[magenta][{locale.upper()}] Downloaded dump [green]✓[/green]",
            )


def get_output_file_compressed(locale: str, snapshot: str) -> Path:
    return Path(os.getenv("CWD", "")) / "data" / locale / f"pages-{snapshot}.xml.bz2"


def get_output_file_uncompressed(file: Path) -> Path:
    return file.with_suffix(file.suffix.replace(".bz2", ""))


def main(locale: str) -> int:
    """Entry point."""

    start = monotonic()
    locale = utils.guess_lang_origin(locale)

    # Get the snapshot to handle
    snapshots = fetch_snapshots(locale)

    # Fetch and uncompress the snapshot file
    for snapshot in snapshots[::-1]:
        file_compressed = get_output_file_compressed(locale, snapshot)
        file_uncompressed = get_output_file_uncompressed(file_compressed)
        try:
            fetch_pages(snapshot, locale, file_compressed)
            decompress(locale, file_compressed, file_uncompressed)
            break
        except HTTPError as exc:
            file_compressed.unlink(missing_ok=True)
            file_uncompressed.unlink(missing_ok=True)
            if exc.response.status_code != 404:
                raise
            log.warning("Wiktionary dump is ongoing ... ")
            log.info("Will use the previous one.")
    else:
        log.error("No Wiktionary dump found!")
        return 1

    log.info("Retrieval done in %s!", timedelta(seconds=monotonic() - start))
    return 0
