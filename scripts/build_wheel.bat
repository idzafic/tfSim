@echo off
rem Build the tfSim wheel on Windows.
rem Usage:  scripts\build_wheel.bat
rem BUILD_DIR and DIST_DIR may be set before the call. Defaults: <repo>\build and <repo>\dist.
setlocal
set "REPO=%~dp0.."
if "%BUILD_DIR%"=="" set "BUILD_DIR=%REPO%\build"
if "%DIST_DIR%"=="" set "DIST_DIR=%REPO%\dist"
if "%PYTHON%"=="" set "PYTHON=python"

if not exist "%BUILD_DIR%\venv-build\Scripts\python.exe" (
    %PYTHON% -m venv "%BUILD_DIR%\venv-build" || exit /b 1
    "%BUILD_DIR%\venv-build\Scripts\python.exe" -m pip install --quiet --upgrade pip build || exit /b 1
)

set "SRC_COPY=%BUILD_DIR%\src-copy"
if exist "%SRC_COPY%" rmdir /s /q "%SRC_COPY%"
mkdir "%SRC_COPY%"
copy /y "%REPO%\pyproject.toml" "%SRC_COPY%\" >nul
copy /y "%REPO%\README_wheel.md" "%SRC_COPY%\" >nul
copy /y "%REPO%\LICENSE" "%SRC_COPY%\" >nul
xcopy /e /i /q "%REPO%\src" "%SRC_COPY%\src" >nul

"%BUILD_DIR%\venv-build\Scripts\python.exe" -m build --outdir "%DIST_DIR%" "%SRC_COPY%" || exit /b 1
dir "%DIST_DIR%\tfsim-*"
endlocal
