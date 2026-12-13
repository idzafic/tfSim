#!/usr/bin/env bash
# Build the tfSim wheel (pure Python, py3-none-any) and the source archive.
#
# Usage:  scripts/build_wheel.sh
# Options are set by environment variables:
#   BUILD_DIR  folder for the build virtual environment and temporary files (default: <repo>/build)
#   DIST_DIR   folder for the wheel and the source archive (default: <repo>/dist)
#   PYTHON     Python 3.10 or newer (default: python3)
#   COPY_TO_WHEELS=1  also copy the wheel to <repo>/wheels
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${BUILD_DIR:-$REPO/build}"
DIST_DIR="${DIST_DIR:-$REPO/dist}"
PYTHON="${PYTHON:-python3}"

mkdir -p "$BUILD_DIR" "$DIST_DIR"
VENV="$BUILD_DIR/venv-build"
if [ ! -x "$VENV/bin/python" ]; then
    "$PYTHON" -m venv "$VENV"
    "$VENV/bin/python" -m pip install --quiet --upgrade pip build
fi

# setuptools writes build/ and *.egg-info next to the sources. Work on a copy in BUILD_DIR so the source tree stays clean.
SRC_COPY="$BUILD_DIR/src-copy"
rm -rf "$SRC_COPY"
mkdir -p "$SRC_COPY"
cp "$REPO/pyproject.toml" "$REPO/README_wheel.md" "$REPO/LICENSE" "$SRC_COPY/"
cp -R "$REPO/src" "$SRC_COPY/src"
find "$SRC_COPY" -name "__pycache__" -type d -prune -exec rm -rf {} +

"$VENV/bin/python" -m build --outdir "$DIST_DIR" "$SRC_COPY"

echo
echo "Built:"
ls -l "$DIST_DIR"/tfsim-*

if [ "${COPY_TO_WHEELS:-0}" = "1" ]; then
    mkdir -p "$REPO/wheels"
    cp "$DIST_DIR"/tfsim-*-py3-none-any.whl "$REPO/wheels/"
    echo "Copied the wheel to $REPO/wheels"
fi
