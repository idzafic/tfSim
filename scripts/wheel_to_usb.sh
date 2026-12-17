#!/usr/bin/env bash
# Build the tfSim wheel (py3-none-any) and the source archive, then copy both to the USB backup drive.
#
# Usage:  scripts/wheel_to_usb.sh
#   The build runs on the RAM disk when there is one (scripts/build_wheel.sh does the build).
#   The files go to <dest>/YYYYMMDD/, next to the tfSimGUI packages of the same day:
#     tfsim-<version>-py3-none-any.whl, tfsim-<version>.tar.gz, SHA256SUMS.txt
#
# Environment:
#   TFSIM_BACKUP  destination folder (default: /Volumes/Backup/tfSim)
#   RAM           RAM disk (default: /Volumes/RAMDisk; the repo build/ folder is used when it is missing)
#   PYTHON        Python 3.10 or newer (default: python3)
#   WAIT          seconds to wait for the drive (default: 600)
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST_ROOT="${TFSIM_BACKUP:-/Volumes/Backup/tfSim}"
RAM="${RAM:-/Volumes/RAMDisk}"
WAIT="${WAIT:-600}"
DATE="$(date +%Y%m%d)"

if [ -d "$RAM" ] && [ -w "$RAM" ]; then WORK="$RAM/Build/tfSim_wheel"; else WORK="$REPO/build/wheel_usb"; fi
export BUILD_DIR="$WORK/build"
export DIST_DIR="$WORK/dist"
rm -rf "$DIST_DIR"

echo "== building the wheel in $WORK"
"$REPO/scripts/build_wheel.sh"

WHL="$(ls "$DIST_DIR"/tfsim-*-py3-none-any.whl | head -1)"
SDIST="$(ls "$DIST_DIR"/tfsim-*.tar.gz | head -1)"
[ -f "$WHL" ] && [ -f "$SDIST" ] || { echo "error: no wheel or source archive in $DIST_DIR" >&2; exit 1; }

# quick check: the wheel installs into a clean environment and imports
echo "== checking the wheel"
"$BUILD_DIR/venv-build/bin/python" -m venv "$WORK/venv-check"
"$WORK/venv-check/bin/python" -m pip install --quiet --no-deps "$WHL"
"$WORK/venv-check/bin/python" -c "import tfsim; print('tfsim', tfsim.__version__)"

# the USB drive: wait for it when it is not attached yet
VOL="$(echo "$DEST_ROOT" | awk -F/ '$2=="Volumes"{print "/"$2"/"$3}')"
if [ -n "$VOL" ] && [ ! -d "$VOL" ]; then
    echo "== waiting up to ${WAIT}s for $VOL"
    t=0; while [ ! -d "$VOL" ] && [ $t -lt "$WAIT" ]; do sleep 5; t=$((t + 5)); done
    [ -d "$VOL" ] || { echo "error: $VOL is not attached; the wheel is in $DIST_DIR" >&2; exit 1; }
fi

DEST="$DEST_ROOT/$DATE"
mkdir -p "$DEST"
cp -p "$WHL" "$SDIST" "$DEST/"
( cd "$DEST" && shasum -a 256 "$(basename "$WHL")" "$(basename "$SDIST")" > SHA256SUMS.txt )
sync

echo
echo "Copied to $DEST:"
ls -l "$DEST/$(basename "$WHL")" "$DEST/$(basename "$SDIST")" "$DEST/SHA256SUMS.txt"
