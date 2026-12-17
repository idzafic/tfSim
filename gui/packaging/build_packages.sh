#!/bin/bash
# tfSimGUI packages for every system this Mac can build, always with cross compilation:
#
#   Apple Silicon Mac : macOS arm64 (macOS 14.3+), macOS x64 cross-compiled (macOS 12.3+),
#                       Linux arm64 (docker, native), Linux x64 (docker, Rosetta / QEMU)
#   Intel Mac         : macOS x64 (12.3+), Linux x64 (docker, native), Linux arm64 (docker, emulated)
#   Windows x64       : not from a Mac (MSVC); tfSimGUI.xml already has the Windows settings
#
# Every package holds the app, the tfsim Python package as an app resource (<res>/python/tfsim, run with
# PYTHONPATH), all examples (networks, demos, FLOC cases) in <res>/examples and next to the app, and a README.
# Output, named like the natID release files:
#   /Volumes/Backup/tfSim/YYYYMMDD/tfSimGUI_<os>_<arch>_YYYYMMDD.7z   os = macOS | linux, arch = arm64 | x64
#   /Volumes/Backup/tfSim/YYYYMMDD/logs/, report.txt
#
#   ./build_packages.sh            asks before starting colima / creating docker images
#   ./build_packages.sh -y         no questions
#   ./build_packages.sh -y macOS_x64 linux_arm64     only these targets
#
# Environment: TFSIM_BACKUP (default /Volumes/Backup/tfSim), RAM (default /Volumes/RAMDisk),
#   NATID_DOCKERS (default ~/other_bin/dockers), TFSIM_REPO (examples/LICENSE when this tree has none,
#   default ~/Documents/GitHub/tfSim), JOBS, KEEP_WORK=1 (keep the RAM disk work folder)
#
# Build folders are on the RAM disk and deleted after linking. The natID libraries of the host target come
# from ~/natID.SDK/bin/lib; every other target builds its own (macOS x64 in a shadow HOME on the RAM disk,
# Linux in the container). ~/natID.SDK, ~/other_bin and the source tree are never changed.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
GUI="$(dirname "$HERE")"
ROOT="$(dirname "$GUI")"
RAM="${RAM:-/Volumes/RAMDisk}"
BACKUP="${TFSIM_BACKUP:-/Volumes/Backup/tfSim}"
DOCKERS="${NATID_DOCKERS:-$HOME/other_bin/dockers}"
TFSIM_REPO="${TFSIM_REPO:-$HOME/Documents/GitHub/tfSim}"
SDK="$HOME/natID.SDK"
DATE=$(date +%Y%m%d)
YES=0; SEL=""
for a; do case "$a" in -y|--yes) YES=1 ;; -h|--help) awk 'NR>1 && /^#/{sub(/^# ?/,"");print;next} NR>1{exit}' "$0"; exit 0 ;;
                       macOS_*|linux_*) SEL="$SEL $a" ;; *) echo "unknown argument $a"; exit 2 ;; esac; done

C_B=$'\033[1m'; C_G=$'\033[32m'; C_R=$'\033[31m'; C_Y=$'\033[33m'; C_0=$'\033[0m'
[ -t 1 ] || { C_B=; C_G=; C_R=; C_Y=; C_0=; }
now() { date +%H:%M:%S; }
ask_yn() { local a; if [ $YES = 1 ]; then [ "$2" = Y ]; return; fi
           read -r -p "$1 [$( [ "$2" = Y ] && echo Y/n || echo y/N )] " a || a=""; a="${a:-$2}"; [[ "$a" =~ ^[Yy] ]]; }
die() { echo "${C_R}$*${C_0}"; exit 1; }

# ---------------------------------------------------------------- host and targets
[ "$(uname -s)" = Darwin ] || die "run this script on a Mac (Windows packages are built on Windows)"
HOST_ARCH=x64; [ "$(uname -m)" = arm64 ] && HOST_ARCH=arm64
[ "$(sysctl -in sysctl.proc_translated 2>/dev/null)" = 1 ] && HOST_ARCH=arm64
if [ $HOST_ARCH = arm64 ]; then ALL="macOS_arm64 macOS_x64 linux_arm64 linux_x64"; else ALL="macOS_x64 linux_x64 linux_arm64"; fi
TARGETS="${SEL:-$ALL}"
for t in $TARGETS; do [[ " $ALL " == *" $t "* ]] || die "$t cannot be built on this Mac ($HOST_ARCH)"; done
echo "${C_B}tfSimGUI packages${C_0}  host macOS $HOST_ARCH, $(date '+%Y-%m-%d %H:%M'), targets: $TARGETS"

# ---------------------------------------------------------------- checks
CMAKE="$(command -v cmake || echo /Applications/CMake.app/Contents/bin/cmake)"; [ -x "$CMAKE" ] || die "cmake not found"
ZIP7=""; for z in "$HOME/other_bin/7z/7zz" "$(command -v 7zz 2>/dev/null)" "$(command -v 7z 2>/dev/null)"; do
    [ -n "$z" ] && [ -x "$z" ] && { ZIP7="$z"; break; }; done
[ -n "$ZIP7" ] || die "7-Zip (7zz) not found: brew install sevenzip"
mount | grep -q " on $RAM " || die "$RAM is not mounted (create the RAM disk first)"
[ -f "$GUI/CMakeLists.txt" ] && [ -f "$ROOT/src/tfsim/__init__.py" ] || die "expected <root>/gui and <root>/src/tfsim around $HERE"
while :; do
    BROOT="${BACKUP%/*}"   # /Volumes/Backup must be a mounted disk
    if [ -d "$BROOT" ] && { [[ "$BROOT" != /Volumes/* ]] || mount | grep -q " on $BROOT "; } && mkdir -p "$BACKUP" 2>/dev/null && [ -w "$BACKUP" ]; then break; fi
    echo "${C_Y}The backup disk for $BACKUP is not connected.${C_0}"
    [ $YES = 1 ] && exit 1
    read -r -p "Connect it and press Enter (q = quit): " a || exit 1; [ "$a" = q ] && exit 1
done
DEST="$BACKUP/$DATE"; LOGDIR="$DEST/logs"; REPORT="$DEST/report.txt"
mkdir -p "$LOGDIR" || die "cannot create $DEST"

VERSION=$(sed -nE 's/^__version__ *= *"([^"]+)".*/\1/p' "$ROOT/src/tfsim/__init__.py" | head -1)
VNUM=$(echo "$VERSION" | grep -oE '^[0-9]+(\.[0-9]+)*'); [ -n "$VNUM" ] || VNUM=0.0.0
echo "  ok  tfsim $VERSION, sources $ROOT"
echo "  ok  output $DEST ($(df -h "$DEST" | awk 'NR==2{print $4}') free), RAM disk $(df -h "$RAM" | awk 'NR==2{print $4}') free"

NEED_DOCKER=0; [[ " $TARGETS " == *" linux_"* ]] && NEED_DOCKER=1
if [ $NEED_DOCKER = 1 ]; then
    if ! docker info >/dev/null 2>&1; then
        command -v colima >/dev/null || die "Docker is not running (start Docker or install colima: $DOCKERS/mac/1_install_docker.sh)"
        ask_yn "Docker is not running. Start colima now?" Y && colima start || die "Docker is not running"
    fi
    if [ $HOST_ARCH = arm64 ] && [[ " $TARGETS " == *" linux_x64 "* ]] && ! grep -qE '^ *rosetta: *true' "$HOME/.colima/default/colima.yaml" 2>/dev/null; then
        echo "${C_Y}  --  colima runs without Rosetta: Linux x64 is emulated with QEMU (slow).${C_0}"
        ask_yn "Restart colima with Rosetta (colima stop; colima start --vm-type vz --vz-rosetta)?" N \
            && { colima stop && colima start --vm-type vz --vz-rosetta || die "colima restart failed"; }
    fi
    echo "  ok  docker $(docker info --format '{{.OSType}}/{{.Architecture}}, {{.NCPU}} CPUs' 2>/dev/null)"
fi

# ---------------------------------------------------------------- logging
{ echo "tfSimGUI packages $DATE, tfsim $VERSION, host macOS $HOST_ARCH, started $(now)"; echo "targets: $TARGETS"; } >> "$REPORT"
STEP=""; STEP_T0=0
step() { STEP="$*"; STEP_T0=$(date +%s); echo; echo "${C_B}==== [$(now)] $STEP${C_0}"; }
step_done() {   # step_done OK|FAILED [note]
    local st="$1"; shift; local dt=$(( $(date +%s) - STEP_T0 )) col=$C_G; [ "$st" = OK ] || col=$C_R
    printf '     %s%-6s%s %s (%dm%02ds) %s\n' "$col" "$st" "$C_0" "$STEP" $((dt/60)) $((dt%60)) "$*"
    printf '[%s] %-6s %s (%dm%02ds) %s\n' "$(now)" "$st" "$STEP" $((dt/60)) $((dt%60)) "$*" >> "$REPORT"
}
# run_logged <log name> <command...>: output to $LOGDIR/<name>.log, the console shows "## ..." lines and errors
run_logged() {
    local log="$LOGDIR/$1.log"; shift
    echo "### $(date)  $*" >> "$log"
    "$@" >> "$log" 2>&1 &
    local pid=$! shown; shown=$(grep -c '^## ' "$log" 2>/dev/null)
    while kill -0 $pid 2>/dev/null; do
        local n; n=$(grep -c '^## ' "$log"); if [ "$n" -gt "$shown" ]; then grep '^## ' "$log" | tail -n $((n-shown)) | sed 's/^## */     > /'; shown=$n; fi
        sleep 2
    done
    wait $pid; local rc=$?
    local n; n=$(grep -c '^## ' "$log"); [ "$n" -gt "$shown" ] && grep '^## ' "$log" | tail -n $((n-shown)) | sed 's/^## */     > /'
    if [ $rc -ne 0 ]; then
        echo "${C_R}     failed (exit $rc), log: $log${C_0}"
        grep -E -i ' error|error:|fatal|undefined reference' "$log" | tail -6 | sed 's/^/       /'
        tail -n 4 "$log" | sed 's/^/       /'
    fi
    return $rc
}
zip7() {   # zip7 <out.7z> <folder>: the contents of folder (same settings as the natID release)
    rm -f "$1"; ( cd "$2" && "$ZIP7" a -t7z "$1" ./* -mx=9 -m0=lzma2 -md=256m -mfb=273 -ms=on -mmt=on -bb0 -bd )
}
human_size() { du -sh "$1" 2>/dev/null | awk '{print $1}'; }

# ---------------------------------------------------------------- staging (once, for every target)
W="$RAM/Build/tfSimGUI_pkg"; rm -rf "$W"; mkdir -p "$W"
ST="$W/stage"
RS=(rsync -a --exclude __pycache__ --exclude '*.pyc' --exclude .DS_Store --exclude .pytest_cache --exclude tfsim_out)
step "staging: gui, tfsim $VERSION, examples"
EX="$ROOT/examples"; [ -d "$EX" ] || EX="$TFSIM_REPO/examples"
LIC="$ROOT/LICENSE"; [ -f "$LIC" ] || LIC="$TFSIM_REPO/LICENSE"; [ -f "$LIC" ] || LIC="$SDK/DevEnv/License.txt"
mkdir -p "$ST/src" "$ST/pkg/python" "$ST/pkg/examples/networks" "$ST/packaging"
"${RS[@]}" --exclude build --exclude Build --exclude out --exclude packaging "$GUI/" "$ST/gui/" \
 && "${RS[@]}" "$ROOT/src/tfsim" "$ST/src/" && cp -p "$ROOT/pyproject.toml" "$ST/" \
 && "${RS[@]}" "$ROOT/src/tfsim" "$ST/pkg/python/" \
 && "${RS[@]}" "$GUI/examples/" "$ST/pkg/examples/networks/" \
 && cp -p "$LIC" "$ST/pkg/LICENSE" \
 && "${RS[@]}" "$HERE/tfSimGUI.xml" "$HERE/in_docker.sh" "$ST/packaging/"
rc=$?
if [ $rc = 0 ] && [ -d "$EX" ]; then
    # scripts and network files only: no COMTRADE records (demos/output is made by demos/run_demos.py)
    for d in demos FLOC; do [ -d "$EX/$d" ] && "${RS[@]}" --exclude output --exclude '*.cfg' --exclude '*.dat' --exclude '*.CFG' --exclude '*.DAT' "$EX/$d" "$ST/pkg/examples/"; done
    [ -f "$EX/README.md" ] && cp -p "$EX/README.md" "$ST/pkg/examples/"
else echo "${C_Y}     no examples folder ($ROOT/examples, $TFSIM_REPO/examples): only the network examples${C_0}"; fi
# version of the package in the staged DevRes.xml (SetupCollector: app, .deb and Info.plist version)
sed -i '' -E "s/(<DevRes[^>]*) version=\"[^\"]*\"/\1 version=\"$VNUM\"/; s/versionDate=\"[^\"]*\"/versionDate=\"$(date +%Y-%m-%d)\"/" "$ST/gui/res/DevRes.xml"
cat > "$ST/README.txt" <<EOF
tfSimGUI $VERSION ($(date +%Y-%m-%d)) - desktop front end of tfSim (Transient Fault Simulator)
https://github.com/idzafic/tfSim

tfSimGUI runs the simulations with Python. Needed: Python 3.10 or newer with numpy, scipy and matplotlib
(see Help in the app: App menu > About tfSim). The tfsim Python package itself is installed with the app.

macOS   : copy "TFSim GUI.app" to /Applications. Python from https://www.python.org/downloads/ or Homebrew, then
          python3 -m pip install numpy scipy matplotlib
          The app is not notarized: open it the first time with right click > Open.
Linux   : sudo apt install ./tfsimgui_*.deb   (installs python3, python3-numpy, python3-scipy, python3-matplotlib)
          Ubuntu 24.04 or newer, Debian 13 (also Raspberry Pi OS Trixie 64-bit).

examples/ : networks (also in the app: File > Examples), demos and fault location cases (FLOC): network XML files
            and Python scripts, no COMTRADE records (run demos/run_demos.py or the FLOC case scripts to make them).
Results of examples opened from the app are written to Documents/tfSim/tfsim_out.
EOF
NNET=$(ls "$ST/pkg/examples/networks" | wc -l | xargs)
[ $rc = 0 ] && step_done OK "$NNET networks, examples: $(ls "$ST/pkg/examples" | tr '\n' ' ')" || { step_done FAILED; exit 1; }

# package folder of a target: the setup files + examples + README + LICENSE
make_7z() {   # make_7z <target> <folder with the setup files>
    local t="$1" P="$W/pkg_$1"; rm -rf "$P"; mkdir -p "$P"
    cp -R "$2/." "$P/" && cp -R "$ST/pkg/examples" "$P/examples" && cp -p "$ST/README.txt" "$ST/pkg/LICENSE" "$P/" || return 1
    local Z="$DEST/tfSimGUI_${t}_$DATE.7z"
    run_logged "${t}_7z" zip7 "$Z" "$P" || return 1
    rm -rf "$P"
    echo "     $Z ($(human_size "$Z"))"
}

# ---------------------------------------------------------------- SetupCollector for macOS (current sources)
SC=""
build_setupcollector() {
    step "SetupCollector (current sources, macOS $HOST_ARCH)"
    local th="$W/tools/home" bd="$W/tools/build"
    shadow_home "$th"; cp -p "$SDK/bin/lib/zlib.a" "$th/natID.SDK/bin/lib/" 2>/dev/null
    if run_logged tools env HOME="$th" CXXFLAGS=-Wno-return-mismatch OBJCXXFLAGS=-Wno-return-mismatch "$CMAKE" -S "$SDK/CPProjects/System/SetupCollector" -B "$bd" -DCMAKE_BUILD_TYPE=Release \
       && run_logged tools env HOME="$th" "$CMAKE" --build "$bd" --parallel "${JOBS:-8}" && [ -x "$th/other_bin/SetupCollector" ]; then
        cp -p "$th/other_bin/SetupCollector" "$W/tools/SetupCollector"; SC="$W/tools/SetupCollector"; step_done OK
    else step_done FAILED; fi
    rm -rf "$bd" "$RAM/Out/SetupCollectorSol"
}
# shadow HOME: natID.SDK/* are links to ~/natID.SDK, only bin/lib and other_bin are its own (cross builds, tools)
shadow_home() {
    local sh="$1" e n; mkdir -p "$sh/natID.SDK/bin/lib" "$sh/other_bin"
    for e in "$SDK"/*; do n="$(basename "$e")"; [ "$n" = bin ] || [ -e "$sh/natID.SDK/$n" ] || ln -s "$e" "$sh/natID.SDK/$n"; done
    for e in "$SDK"/bin/*; do n="$(basename "$e")"; [ "$n" = lib ] || [ -e "$sh/natID.SDK/bin/$n" ] || ln -s "$e" "$sh/natID.SDK/bin/$n"; done
    [ -d "$HOME/natID.GitHub" ] && [ ! -e "$sh/natID.GitHub" ] && ln -s "$HOME/natID.GitHub" "$sh/natID.GitHub"
    return 0
}

# ---------------------------------------------------------------- macOS target
LIBS="mainUtils dataProvider natGUI natPlot"
build_macos() {   # build_macos arm64|x64
    local arch="$1" t="macOS_$1" bhome="$HOME" xenv=(CXXFLAGS=-Wno-return-mismatch OBJCXXFLAGS=-Wno-return-mismatch)
    local want=arm64 minos=14.3; [ "$arch" = x64 ] && { want=x86_64; minos=12.3; }
    local gen=(); command -v ninja >/dev/null && gen=(-G Ninja)
    [ -n "$SC" ] || { step "$t"; step_done FAILED "no SetupCollector"; return 1; }
    if [ "$arch" != "$HOST_ARCH" ]; then
        bhome="$W/home_$t"; shadow_home "$bhome"; xenv+=(CMAKE_APPLE_SILICON_PROCESSOR=x86_64)
    fi
    local lib="$bhome/natID.SDK/bin/lib"
    benv() { env HOME="$bhome" "${xenv[@]}" "$@"; }
    cbuild() {   # cbuild <log> <name> <source> [targets]
        local log="$1" bd="$W/build_${t}_$2" src="$3"; shift 3; local tg=(); [ $# -gt 0 ] && tg=(--target "$@")
        rm -rf "$bd"
        run_logged "$log" benv "$CMAKE" -S "$src" -B "$bd" ${gen[@]+"${gen[@]}"} -DCMAKE_BUILD_TYPE=Release \
            && run_logged "$log" benv "$CMAKE" --build "$bd" --parallel "${JOBS:-$(sysctl -n hw.ncpu)}" ${tg[@]+"${tg[@]}"}
        local rc=$?; rm -rf "$bd"; return $rc
    }
    if [ "$bhome" != "$HOME" ]; then
        step "$t: natID libraries ($LIBS) cross-compiled for $want, macOS $minos"
        if cbuild "${t}_libs" ThirdParty "$SDK/CPProjects/ThirdParty/ALL" \
           && cbuild "${t}_libs" natID "$SDK/CPProjects/natIDDeliverables/2 .RebuildAll/macOS" $LIBS; then step_done OK
        else step_done FAILED; return 1; fi
    else
        step "$t: natID libraries from ~/natID.SDK/bin/lib"
        local m=""; for l in $LIBS; do [ -f "$lib/$l.dylib" ] || m="$m $l"; done
        [ -z "$m" ] && step_done OK || { step_done FAILED "missing:$m (build natID Release first)"; return 1; }
    fi
    step "$t: tfSimGUI Release"
    rm -rf "$RAM/Out/TFSimGUI/Release"
    cbuild "${t}_tfSimGUI" tfSimGUI "$ST/gui" && [ -x "$RAM/Out/TFSimGUI/Release/tfSimGUI.app/Contents/MacOS/tfSimGUI" ] \
        && step_done OK || { step_done FAILED; return 1; }
    step "$t: SetupCollector (app bundle with python + examples)"
    local SR="$W/setup_$t"; rm -rf "$SR"; mkdir -p "$SR"
    local vars="RAMDisk=$SR;TFSimGUIDev=$ST/gui;TFSimStage=$ST/pkg"
    [ "$bhome" != "$HOME" ] && vars="$vars;MyDLib=$lib"
    if ! run_logged "${t}_setup" "$SC" "$ST/packaging/tfSimGUI.xml" -exec="$RAM/Out/TFSimGUI/Release" -var="$vars"; then step_done FAILED; return 1; fi
    local app; app="$(ls -d "$SR"/Setup/ALL_Bundles/*.app 2>/dev/null | head -1)"
    [ -n "$app" ] || { step_done FAILED "no .app in $SR/Setup/ALL_Bundles"; return 1; }
    # checks: CPU and minimum macOS of every binary, the python package and examples, the signature
    local bad="" f a mo
    for f in "$app/Contents/MacOS/"* "$app/Contents/Frameworks/"*.dylib; do
        a=$(lipo -archs "$f" 2>/dev/null); mo=$(otool -l "$f" | awk '/LC_BUILD_VERSION/{x=1} x&&/minos/{print $2; exit}')
        [ "$a" = "$want" ] || bad="$bad $(basename "$f"):$a"
        [ "$mo" = "$minos" ] || bad="$bad $(basename "$f"):minos=$mo"
    done
    [ -f "$app/Contents/Resources/python/tfsim/api.py" ] || bad="$bad no-python"
    [ -n "$(ls "$app/Contents/Resources/examples/networks" 2>/dev/null)" ] || bad="$bad no-examples"
    codesign --verify --deep --strict "$app" 2>/dev/null || { codesign --force --deep --sign - "$app" >/dev/null 2>&1 && codesign --verify --deep --strict "$app" 2>/dev/null; } || bad="$bad signature"
    [ -z "$bad" ] || { step_done FAILED "$bad"; return 1; }
    step_done OK "$(basename "$app"), $want, macOS $minos+"
    step "$t: tfSimGUI_${t}_$DATE.7z"
    make_7z "$t" "$SR/Setup/ALL_Bundles" && step_done OK "$(human_size "$DEST/tfSimGUI_${t}_$DATE.7z")" || { step_done FAILED; return 1; }
    rm -rf "$SR" "$RAM/Out/TFSimGUI/Release"
    [ "$bhome" != "$HOME" ] && rm -rf "$bhome"
    return 0
}

# ---------------------------------------------------------------- Linux target (docker)
build_linux() {   # build_linux arm64|x64
    local arch="$1" t="linux_$1" da=aarch64 pl=linux/arm64
    [ "$arch" = x64 ] && { da=x86_64; pl=linux/amd64; }
    local img="natid-dev:ubuntu24.04-$da" cname="tfsimgui-$da-$$"
    step "$t: docker image $img"
    if [ "$(docker image inspect -f '{{.Architecture}}' "$img" 2>/dev/null)" != "${pl#linux/}" ]; then
        [ -x "$DOCKERS/mac/2_create_images.sh" ] || { step_done FAILED "no $DOCKERS/mac/2_create_images.sh"; return 1; }
        ask_yn "     $img is missing. Create it now (10-30 min, emulated CPU much longer)?" Y || { step_done FAILED "image missing"; return 1; }
        run_logged "${t}_image" "$DOCKERS/mac/2_create_images.sh" --arch "$da" natid </dev/null || { step_done FAILED; return 1; }
    fi
    local gtk; gtk=$(docker run --rm --platform "$pl" --entrypoint sh "$img" -c 'pkg-config --modversion gtk4' 2>/dev/null)
    printf '4.14\n%s\n' "$gtk" | sort -V -C 2>/dev/null && step_done OK "GTK $gtk" || { step_done FAILED "GTK '$gtk' < 4.14"; return 1; }

    step "$t: build in docker (natID libs, SetupCollector, tfSimGUI, .deb)"
    local M=(-v "$SDK:/root/natID.SDK" --mount "type=volume,dst=/root/natID.SDK/bin/lib" -v "natid-ramdisk-$da:/media/RAMDisk")
    [ -d "$HOME/natID.GitHub" ] && M+=(-v "$HOME/natID.GitHub:/root/natID.GitHub:ro")
    [ "$da" = x86_64 ] && [ -z "$(ls -A "$SDK/bin/MKL2024/lib/lin" 2>/dev/null)" ] && M+=(-v "natid-mkl:/root/natID.SDK/bin/MKL2024")
    docker rm -f "$cname" >/dev/null 2>&1
    local rc=1 O="$W/out_$t"; rm -rf "$O"
    if docker create --name "$cname" --platform "$pl" "${M[@]}" ${JOBS:+-e JOBS="$JOBS"} --entrypoint bash "$img" /stage/packaging/in_docker.sh >/dev/null \
       && docker cp "$ST/." "$cname:/stage" >/dev/null; then
        run_logged "${t}_docker" docker start -a "$cname"; rc=$?
        docker cp "$cname:/out" "$O" >/dev/null 2>&1
    fi
    docker rm -f -v "$cname" >/dev/null 2>&1
    if [ $rc = 0 ] && ls "$O"/*.deb >/dev/null 2>&1; then step_done OK "$(ls "$O" | tr '\n' ' ')"; else step_done FAILED "see $LOGDIR/${t}_docker.log"; return 1; fi
    step "$t: tfSimGUI_${t}_$DATE.7z"
    make_7z "$t" "$O" && step_done OK "$(human_size "$DEST/tfSimGUI_${t}_$DATE.7z")" || { step_done FAILED; return 1; }
    rm -rf "$O"
    return 0
}

# ---------------------------------------------------------------- run
T0=$(date +%s); FAILED=""
[[ " $TARGETS " == *" macOS_"* ]] && build_setupcollector
for t in $TARGETS; do
    echo; echo "${C_B}################ $t ($(now))${C_0}"; TT=$(date +%s)
    case "$t" in macOS_*) build_macos "${t#macOS_}" ;; linux_*) build_linux "${t#linux_}" ;; esac
    rc=$?; [ $rc = 0 ] || FAILED="$FAILED $t"
    echo "[$(now)] TARGET $t $( [ $rc = 0 ] && echo OK || echo FAILED ) ($(( ($(date +%s)-TT)/60 )) min)" >> "$REPORT"
done
[ "${KEEP_WORK:-0}" = 1 ] || rm -rf "$W"
DT=$(( $(date +%s) - T0 ))
echo "finished $(now), $((DT/60)) min" >> "$REPORT"
echo; echo "${C_B}================ summary ($((DT/60)) min) ================${C_0}"
ls -lh "$DEST"/tfSimGUI_*_"$DATE".7z 2>/dev/null | awk '{printf "  %6s  %s\n",$5,$9}'
echo "  report: $REPORT"
[ -z "$FAILED" ] || { echo "${C_R}Failed:$FAILED${C_0}"; exit 1; }
echo "${C_G}All packages OK${C_0}"
