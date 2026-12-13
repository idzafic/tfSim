#!/usr/bin/env bash
# Run the test suite against the sources in src/ (no installation needed).
#
# Usage:  scripts/run_tests.sh [pytest options]
# BUILD_DIR sets the folder of the test virtual environment (default: <repo>/build).
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${BUILD_DIR:-$REPO/build}"
PYTHON="${PYTHON:-python3}"
VENV="$BUILD_DIR/venv-test"

if [ ! -x "$VENV/bin/python" ]; then
    mkdir -p "$BUILD_DIR"
    "$PYTHON" -m venv "$VENV"
    "$VENV/bin/python" -m pip install --quiet --upgrade pip
    "$VENV/bin/python" -m pip install --quiet numpy scipy matplotlib pytest
fi

cd "$REPO"
PYTHONPATH="$REPO/src" "$VENV/bin/python" -m pytest -p no:cacheprovider tests "$@"
