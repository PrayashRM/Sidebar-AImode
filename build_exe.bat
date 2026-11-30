@echo off
REM Build script for Google AI Sidebar
REM Usage: build_exe.bat [options]
REM Options:
REM   debug     - Build with console window for debugging
REM   clean     - Clean build cache before building
REM   help      - Show this help message

setlocal

set SCRIPT_DIR=%~dp0
set DIST_DIR=%SCRIPT_DIR%dist
set BUILD_DIR=%SCRIPT_DIR%build

if exist "%SCRIPT_DIR%.venv\Scripts\python.exe" (
    set PYTHON_EXE=%SCRIPT_DIR%.venv\Scripts\python.exe
) else (
    set PYTHON_EXE=python
)

REM Parse arguments
set BUILD_MODE=release
set CLEAN_BUILD=0

:parse_args
if "%~1"=="" goto end_parse
if /i "%~1"=="debug" set BUILD_MODE=debug
if /i "%~1"=="clean" set CLEAN_BUILD=1
if /i "%~1"=="help" goto show_help
shift
goto parse_args

:show_help
echo Build script for Google AI Sidebar
echo.
echo Usage: build_exe.bat [options]
echo.
echo Options:
echo   debug     - Build with console window for debugging
echo   clean     - Clean build cache before building
echo   help      - Show this help message
echo.
echo Output: dist\GoogleAI_Sidebar.exe
goto end

:end_parse

echo ============================================
echo Google AI Sidebar - Build Script
echo ============================================
echo Build mode: %BUILD_MODE%
echo Python: %PYTHON_EXE%
echo.

cd /d "%SCRIPT_DIR%"

if "%CLEAN_BUILD%"=="1" (
    echo Cleaning build cache...
    if exist build rmdir /s /q build
    if exist dist rmdir /s /q dist
    if exist __pycache__ rmdir /s /q __pycache__
    if exist *.pyc del /q *.pyc
    echo Clean complete.
    echo.
)

echo Checking dependencies...
"%PYTHON_EXE%" -c "import webview" 2>nul
if errorlevel 1 (
    echo Error: pywebview not installed
    echo Run: pip install -r requirements.txt
    goto error
)

"%PYTHON_EXE%" -c "import pystray" 2>nul
if errorlevel 1 (
    echo Error: pystray not installed
    echo Run: pip install -r requirements.txt
    goto error
)

"%PYTHON_EXE%" -c "import PyInstaller" 2>nul
if errorlevel 1 (
    echo Error: pyinstaller not installed
    echo Run: pip install -r requirements.txt
    goto error
)

echo Dependencies OK.
echo.

echo Building executable...
echo.

if "%BUILD_MODE%"=="debug" (
    echo [Debug build with console window]
    "%PYTHON_EXE%" -m PyInstaller --console --onefile --name GoogleAI_Sidebar --hidden-import pystray._win32 --hidden-import pystray._util --collect-submodules pystray main.py
) else (
    echo [Release build - no console window]
    "%PYTHON_EXE%" -m PyInstaller --noconfirm GoogleAI_Sidebar.spec
)

if errorlevel 1 (
    echo.
    echo Build FAILED!
    goto error
)

echo.
echo ============================================
echo Build completed successfully!
echo Output: %DIST_DIR%\GoogleAI_Sidebar.exe
echo ============================================
goto end

:error
exit /b 1

:end
