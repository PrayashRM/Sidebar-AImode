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
echo.

REM Change to script directory
cd /d "%SCRIPT_DIR%"

REM Clean build cache if requested
if "%CLEAN_BUILD%"=="1" (
    echo Cleaning build cache...
    if exist build rmdir /s /q build
    if exist dist rmdir /s /q dist
    if exist google_ai_sidebar.spec del /q google_ai_sidebar.spec
    if exist __pycache__ rmdir /s /q __pycache__
    if exist *.pyc del /q *.pyc
    echo Clean complete.
    echo.
)

REM Check dependencies
echo Checking dependencies...
python -c "import pywebview" 2>nul
if errorlevel 1 (
    echo Error: pywebview not installed
    echo Run: pip install -r requirements.txt
    goto error
)

python -c "import pystrich" 2>nul
if errorlevel 1 (
    echo Error: pystrich not installed
    echo Run: pip install -r requirements.txt
    goto error
)

echo Dependencies OK.
echo.

REM Build the executable
echo Building executable...
echo.

if "%BUILD_MODE%"=="debug" (
    echo [Debug build with console window]
    pyinstaller --console --onefile main.py
) else (
    echo [Release build - no console window]
    pyinstaller --noconsole --onefile main.py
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