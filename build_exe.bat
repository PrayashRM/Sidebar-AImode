@echo off
REM Build & Publish script for Google AI Sidebar (C# .NET 8 WPF + WebView2)
setlocal

set SCRIPT_DIR=%~dp0
cd /d "%SCRIPT_DIR%"

where dotnet >nul 2>nul
if %errorlevel%==0 (
    set DOTNET_EXE=dotnet
) else if exist "%LOCALAPPDATA%\Microsoft\dotnet\dotnet.exe" (
    set DOTNET_EXE=%LOCALAPPDATA%\Microsoft\dotnet\dotnet.exe
) else (
    echo Error: .NET 8 SDK not found. Install it from https://dotnet.microsoft.com/download/dotnet/8.0
    exit /b 1
)

echo Publishing GoogleAISidebar (Release, win-x64, self-contained)...
"%DOTNET_EXE%" publish GoogleAISidebar\GoogleAISidebar.csproj -c Release -r win-x64 --self-contained true
if errorlevel 1 (
    echo Build FAILED!
    exit /b 1
)

echo.
echo Build succeeded!
echo Output: %SCRIPT_DIR%GoogleAISidebar\bin\Release\net8.0-windows\win-x64\publish\GoogleAISidebar.exe
