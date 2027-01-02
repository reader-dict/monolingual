#!/bin/bash
#
# Small script to ensure quality checks pass before submitting a commit/PR.
# `uv` is the only requirement.
#
set -eu
cd "$(dirname "$0")"
uv run -q --isolated --no-project --python 3.13 --with-requirements requirements-tests.txt bash -euc '
files="wikidict tests scripts"
ruff format ${files}
ruff check --fix --unsafe-fixes ${files}
mypy ${files}
'
