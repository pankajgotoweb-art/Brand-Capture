@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Build Brand Capture Installer

echo ============================================================
echo Brand Capture - Windows installer build
echo ============================================================
echo.

REM ---- Locate 64-bit Python (3.12 preferred) -------------------
set "PYTHON_CMD="
set "PYTHON_ARGS="
for %%P in (3.12 3.13 3.11) do (
    if not defined PYTHON_CMD (
        py -%%P -c "import os,sys; raise SystemExit(0 if os.path.isfile(sys.executable) else 1)" >nul 2>&1
        if not errorlevel 1 (
            set "PYTHON_CMD=py"
            set "PYTHON_ARGS=-%%P"
        )
    )
)
if not defined PYTHON_CMD (
    echo ERROR: Python 3.12 x64 was not found. Install it and run this script again.
    goto :failed
)

REM ---- Create or repair the build virtual environment ----------
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys" >nul 2>&1
    if errorlevel 1 rmdir /s /q ".venv"
)
if exist ".venv" if not exist ".venv\Scripts\python.exe" rmdir /s /q ".venv"
if not exist ".venv\Scripts\python.exe" (
    echo Creating build environment...
    %PYTHON_CMD% %PYTHON_ARGS% -m venv .venv
    if errorlevel 1 goto :failed
)
echo [1/5] Build environment ready.

echo [2/5] Installing dependencies and PyInstaller...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :failed
".venv\Scripts\python.exe" -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto :failed

REM ---- Version comes from app_version.py (single source of truth) ----
set "APP_VERSION="
set "APP_NUMERIC_VERSION="
REM Interpreter path is left unquoted on purpose: cmd /c strips the outer
REM quotes of a for /f command that contains more than two quote characters.
for /f "tokens=*" %%V in ('.venv\Scripts\python.exe -c "from app_version import APP_VERSION; print(APP_VERSION)"') do set "APP_VERSION=%%V"
for /f "tokens=*" %%V in ('.venv\Scripts\python.exe tools\make_version_info.py --numeric') do set "APP_NUMERIC_VERSION=%%V"
if not defined APP_VERSION goto :failed
if not defined APP_NUMERIC_VERSION goto :failed
echo Building version %APP_VERSION% (file version %APP_NUMERIC_VERSION%)

REM ---- Generate build\version_info.txt (Windows file properties) ----
".venv\Scripts\python.exe" tools\make_version_info.py
if errorlevel 1 goto :failed

REM ---- Clean generated output only (never source or user data) ----
echo [3/5] Cleaning previous build output...
if exist "dist\app" rmdir /s /q "dist\app"
if exist "dist\installer" rmdir /s /q "dist\installer"
if exist "build\pyi" rmdir /s /q "build\pyi"

echo [4/5] Building the application with PyInstaller...
REM The work path is build\pyi so --clean cannot delete build\version_info.txt.
".venv\Scripts\pyinstaller.exe" BrandCapture.spec --noconfirm --clean --distpath "dist\app" --workpath "build\pyi"
if errorlevel 1 goto :failed
if not exist "dist\app\Brand Capture\Brand Capture.exe" (
    echo ERROR: dist\app\Brand Capture\Brand Capture.exe was not produced.
    goto :failed
)

echo [5/5] Compiling the Inno Setup installer...
set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC (
    where ISCC.exe >nul 2>&1
    if not errorlevel 1 set "ISCC=ISCC.exe"
)
if not defined ISCC (
    echo ERROR: Inno Setup 6 or 7 was not found. Install it, then run this file again.
    echo The PyInstaller build is available in dist\app\Brand Capture.
    goto :failed
)

"%ISCC%" "/DMyAppVersion=%APP_VERSION%" "/DMyAppNumericVersion=%APP_NUMERIC_VERSION%" "BrandCapture.iss"
if errorlevel 1 goto :failed
if not exist "dist\installer\BrandCapture_Setup.exe" goto :failed

echo.
echo SUCCESS: Installer created at dist\installer\BrandCapture_Setup.exe
echo Test it on a clean Windows PC before distribution.
if /i not "%CI%"=="true" pause
exit /b 0

:failed
echo.
echo BUILD FAILED. Review the error above.
echo Source files and user data have not been deleted.
if /i not "%CI%"=="true" pause
exit /b 1
