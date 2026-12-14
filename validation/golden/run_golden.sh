#!/usr/bin/env sh
# Rebuild the golden files: sample cells, then run openEBGM in Docker.
#   1. uv run --project pipeline python validation/golden/sample_cells.py
#   2. sh validation/golden/run_golden.sh
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
docker build -t pvsignal-golden "$here"
MSYS_NO_PATHCONV=1 docker run --rm -v "$here:/work" pvsignal-golden
