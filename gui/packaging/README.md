# tfSimGUI packages

`build_packages.sh` compiles tfSimGUI and makes the installable packages for every system the Mac can build,
always with cross compilation. Each package is compressed into one 7z file, named like the natID release files:

```bash
cd gui/packaging
./build_packages.sh -y
```

| Built on | Packages |
|----------|----------|
| Apple Silicon Mac | `tfSimGUI_macOS_arm64_YYYYMMDD.7z` (macOS 14.3+), `tfSimGUI_macOS_x64_YYYYMMDD.7z` (cross-compiled, macOS 12.3+), `tfSimGUI_linux_arm64_YYYYMMDD.7z`, `tfSimGUI_linux_x64_YYYYMMDD.7z` |
| Intel Mac | `tfSimGUI_macOS_x64_…`, `tfSimGUI_linux_x64_…`, `tfSimGUI_linux_arm64_…` (emulated) |

Output: `/Volumes/Backup/tfSim/YYYYMMDD/` with `logs/` and `report.txt`. Single targets:
`./build_packages.sh -y macOS_x64 linux_arm64`. Without `-y` the script asks before it starts colima or creates a
missing docker image.

## What a package holds

* macOS: `TFSim GUI.app` (ad hoc signed); Linux: `tfsimgui_<version>_<arch>.deb`. The `.deb` depends on
  `python3 (>= 3.10)`, `python3-numpy`, `python3-scipy` and `python3-matplotlib`, so `sudo apt install ./tfsimgui_*.deb`
  installs Python too.
* The tfsim Python package as an app resource (`<res>/python/tfsim`). The app runs it with `PYTHONPATH=<res>/python`,
  so no `pip install tfSim` is needed. Only Python and numpy, scipy, matplotlib must be on the system.
* All examples in `<res>/examples`: `networks` (also in the app under File > Examples), `demos` and `FLOC`, as
  network XML files and Python scripts. COMTRADE records (`demos/output`, `*.cfg`, `*.dat`) are left out; the scripts make them. The
  same folder, `README.txt` and `LICENSE` are next to the app in the 7z file. Results of an example opened from
  the app go to `Documents/tfSim/tfsim_out`, because the app folder is read only.

## The app and Python

At startup the app checks the Python interpreter of its settings (version and numpy, scipy, matplotlib). If it is
missing or too old, the app looks for a suitable one (python.org, Homebrew, /usr/bin, ~/.venv, conda; on Windows the
py launcher and `%LOCALAPPDATA%\Programs\Python`) and uses it. If there is none, it shows what to install.
App menu > About tfSim shows the app version, the tfsim package in use, the required Python and the result of the check.
The required versions come from `pyproject.toml` (`requires-python`, `dependencies`) at build time.

## How the targets are built

| Target | natID libraries | Build |
|--------|-----------------|-------|
| macOS, host CPU | `~/natID.SDK/bin/lib` | tfSimGUI Release on the RAM disk |
| macOS x64 on Apple Silicon | mainUtils, dataProvider, natGUI, natPlot built for x86_64 in a shadow `HOME` on the RAM disk (`CMAKE_APPLE_SILICON_PROCESSOR=x86_64`, deployment target 12.3) | same |
| Linux arm64 / x64 | built in the container `natid-dev:ubuntu24.04-<arch>` (`~/other_bin/dockers`, GTK 4.14) | `in_docker.sh` in the container |

SetupCollector is built from the current sources (macOS on the RAM disk, Linux in the container) and uses
`tfSimGUI.xml`. The sources are staged on the RAM disk first (the gui, `src/tfsim`, `pyproject.toml`, the examples);
the staged `res/DevRes.xml` gets the version of `src/tfsim/__init__.py`. The container gets the staged files with
`docker cp` and mounts `~/natID.SDK` (read-write like the natID release, because the EPANET CMake file copies a generated header into its source folder; nothing else is written there); its libraries and build folders live in docker volumes. Nothing in
`~/natID.SDK`, `~/other_bin` or this source tree is changed.

Linux x64 on Apple Silicon runs under Rosetta in colima (`colima start --vm-type vz --vz-rosetta`), otherwise QEMU.
Windows packages are built on Windows (Visual Studio); `tfSimGUI.xml` already has the Windows settings.

## Files

| File | Purpose |
|------|---------|
| `build_packages.sh` | checks, staging, the targets, 7z files, report |
| `in_docker.sh` | the Linux build inside the container |
| `tfSimGUI.xml` | SetupCollector configuration |
| `~/natID.SDK/Common/LinIcons/tfSimGUI` | Linux icons (`lin:icon` in tfSimGUI.xml). The macOS and Windows icons are in `gui/res/appIcon` |
