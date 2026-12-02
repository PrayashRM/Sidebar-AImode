@echo off
REM Run script for Google AI Sidebar (C# .NET 8 WPF + WebView2)
setlocal

set SCRIPT_DIR=%~dp0
set EXE_PATH=%SCRIPT_DIR%GoogleAISidebar\bin\Release\net8.0-windows\win-x64\publish\GoogleAISidebar.exe

if not exist "%EXE_PATH%" (
    echo Published executable not found. Building first...
    call "%SCRIPT_DIR%build_exe.bat"
    if errorlevel 1 exit /b 1
)

echo Starting Google AI Sidebar...
start "" "%EXE_PATH%"
