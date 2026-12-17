#!/bin/bash
# Runs INSIDE the natid-dev:ubuntu24.04-<arch> container (started by build_packages.sh).
# Builds the natID libraries that tfSimGUI needs (Release), the Linux SetupCollector and tfSimGUI, then makes
# the .deb package. Nothing of the host is changed:
#   /root/natID.SDK          natID sources (read-write as in the natID release: EPANET copies a generated header into its source folder)
#   /root/natID.SDK/bin/lib  empty anonymous volume: the libraries of this container
#   /media/RAMDisk           docker volume for the build folders (emptied at the end)
#   /stage                   copied in by docker cp: gui/, src/, pyproject.toml, pkg/ (python, examples, LICENSE),
#                            packaging/ (this script, tfSimGUI.xml)
#   /out                     result, copied out by docker cp: Setup/*.deb (+ install scripts)
# Lines starting with "##" are shown on the host as progress.
set -u
SDK=/root/natID.SDK
SOL="$SDK/CPProjects/natIDDeliverables/2 .RebuildAll/GTK"
B=/media/RAMDisk/tfSimGUI_build
OUT=/media/RAMDisk/Out
SR=/media/RAMDisk/tfSimGUI_setup
JOBS="${JOBS:-$(nproc)}"
LIBS="mainUtils dataProvider natGUI natPlot"
say() { echo "## $*"; }
build() {   # build <name> <source> [targets...]; Release, the build folder is deleted afterwards
    local name="$1" src="$2"; shift 2
    local tg=(); [ $# -gt 0 ] && tg=(--target "$@")
    rm -rf "$B/$name"
    cmake -S "$src" -B "$B/$name" -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build "$B/$name" --parallel "$JOBS" ${tg[@]+"${tg[@]}"}
    local rc=$?
    rm -rf "$B/$name"
    return $rc
}

say "container: $(uname -m), $(. /etc/os-release; echo "$PRETTY_NAME"), GTK $(pkg-config --modversion gtk4), glibc $(ldd --version | head -1 | awk '{print $NF}'), $JOBS jobs"
pkg-config --atleast-version=4.14 gtk4 || { say "ERROR: GTK < 4.14 in this image"; exit 1; }
rm -rf "$B" "$OUT" "$SR"; mkdir -p "$B" "$OUT" "$SR" /out
# x86_64: Intel MKL of the image (DevEnv/MKL.cmake expects natID.SDK/bin/MKL2024)
if [ -d /opt/natid/MKL2024 ] && [ -d "$SDK/bin/MKL2024" ] && [ -z "$(ls -A "$SDK/bin/MKL2024" 2>/dev/null)" ]; then
    cp -a /opt/natid/MKL2024/. "$SDK/bin/MKL2024/" 2>/dev/null
fi

say "1/5 ThirdParty libs (zlib, SQLite, EPANET)"
build ThirdParty "$SDK/CPProjects/ThirdParty/ALL" || { say "ERROR: ThirdParty failed"; exit 1; }

say "2/5 natID libraries: $LIBS"
build natID "$SOL" $LIBS || { say "ERROR: natID libraries failed"; exit 1; }
for l in $LIBS; do [ -f "$SDK/bin/lib/lib$l.so" ] || [ -f "$SDK/bin/lib/$l.so" ] || { say "ERROR: $l.so missing"; ls "$SDK/bin/lib"; exit 1; }; done

say "3/5 SetupCollector for Linux"
build SetupCollector "$SDK/CPProjects/System/SetupCollector" || { say "ERROR: SetupCollector failed"; exit 1; }
SC=/root/other_bin/SetupCollector
[ -x "$SC" ] || { say "ERROR: $SC missing"; exit 1; }

say "4/5 tfSimGUI Release"
build tfSimGUI /stage/gui || { say "ERROR: tfSimGUI failed"; exit 1; }
[ -x "$OUT/TFSimGUI/Release/tfSimGUI" ] || { say "ERROR: no $OUT/TFSimGUI/Release/tfSimGUI"; ls -R "$OUT" | head; exit 1; }

say "5/5 SetupCollector: .deb"
# package dependencies: GTK ($DepGTKv4 of EnvVariables.xml) and Python with numpy, scipy and matplotlib
GTKDEP=$(sed -n 's/.*name="DepGTKv4" value="\([^"]*\)".*/\1/p' "$SDK/DevEnv/SetupCollectors/EnvVariables.xml" | head -1)
[ -n "$GTKDEP" ] || { say "ERROR: no DepGTKv4 in EnvVariables.xml"; exit 1; }
DEPS="$GTKDEP, python3 (>= 3.10), python3-numpy, python3-scipy, python3-matplotlib"
"$SC" /stage/packaging/tfSimGUI.xml -exec="$OUT/TFSimGUI/Release" \
    -var="RAMDisk=$SR;TFSimGUIDev=/stage/gui;TFSimStage=/stage/pkg;TFSimDepends=$DEPS" \
    || { say "ERROR: SetupCollector failed"; exit 1; }
cp -p "$SR"/Setup/*.deb /out/ 2>/dev/null
cp -p "$SR"/Setup/*.sh /out/ 2>/dev/null
ls /out/*.deb >/dev/null 2>&1 || { say "ERROR: no .deb"; ls -R "$SR/Setup" | head -30; exit 1; }
# check the package: python resources, examples and the dependencies
D=$(ls /out/*.deb | head -1)
say "   $(basename "$D"): $(dpkg-deb -f "$D" Version), depends: $(dpkg-deb -f "$D" Depends)"
dpkg-deb -f "$D" Depends | grep -q 'libgtk-4-1' && dpkg-deb -f "$D" Depends | grep -q 'python3-scipy' || { say "ERROR: wrong Depends in the .deb"; exit 1; }
dpkg-deb -c "$D" | grep -q 'python/tfsim/api.py' || { say "ERROR: tfsim package missing in the .deb"; exit 1; }
dpkg-deb -c "$D" | grep -q 'examples/networks/' || { say "ERROR: examples missing in the .deb"; exit 1; }
rm -rf "$B" "$OUT" "$SR"
say "done"
