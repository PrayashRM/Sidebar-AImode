@echo off
REM Run script for Google AI Sidebar
REM Usage: Double-click or run from command line

set SCRIPT_DIR=%~dp0

echo Starting Google AI Sidebar...
echo Press Alt+Space to toggle visibility
echo Right-click tray icon for menu options
echo.

cd /d "%SCRIPT_DIR%"
python main.py

REM If python fails, show error
if errorlevel 1 (
    echo.
    echo ============================================
    echo Failed to start Google AI Sidebar
    echo Make sure Python and dependencies are installed
    echo Run: pip install -r requirements.txt
    echo ============================================
    pause
)