#!/usr/bin/env bash
# Create a virtual environment and install the tfSim wheel into it.
#
# Usage:  scripts/install_wheel.sh [path/to/tfsim-<version>-py3-none-any.whl] [venv folder]
# Without a wheel argument the newest wheel in dist/ or wheels/ is used. The default venv folder is .venv.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-python3}"
WHEEL="${1:-}"
VENV="${2:-$REPO/.venv}"

if [ -z "$WHEEL" ]; then
    WHEEL="$(ls -t "$REPO"/dist/tfsim-*-py3-none-any.whl "$REPO"/wheels/tfsim-*-py3-none-any.whl 2>/dev/null | head -n 1 || true)"
fi
if [ -z "$WHEEL" ] || [ ! -f "$WHEEL" ]; then
    echo "No wheel found. Build one with scripts/build_wheel.sh or give its path." >&2
    exit 1
fi

"$PYTHON" -m venv "$VENV"
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install "$WHEEL"
"$VENV/bin/tfsim" --help > /dev/null
echo "tfSim installed in $VENV from $WHEEL"
echo "Activate it with:  source $VENV/bin/activate"
