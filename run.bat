@echo off
REM Run script for Google AI Sidebar
REM Usage: Double-click or run from command line

setlocal
set SCRIPT_DIR=%~dp0

if exist "%SCRIPT_DIR%.venv\Scripts\python.exe" (
    set PYTHON_EXE=%SCRIPT_DIR%.venv\Scripts\python.exe
) else (
    set PYTHON_EXE=python
)

echo Starting Google AI Sidebar...
echo Press Alt+Space to toggle visibility
echo Right-click tray icon for menu options
echo.

cd /d "%SCRIPT_DIR%"
"%PYTHON_EXE%" main.py

if errorlevel 1 (
    echo.
    echo ============================================
    echo Failed to start Google AI Sidebar
    echo Make sure Python and dependencies are installed
    echo Run: pip install -r requirements.txt
    echo ============================================
    pause
)
