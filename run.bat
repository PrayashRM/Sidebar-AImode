@echo off
REM Run script for Google AI Sidebar (Native .NET 8 WPF + WebView2)
setlocal
set SCRIPT_DIR=%~dp0
set NATIVE_EXE=%SCRIPT_DIR%GoogleAISidebar\bin\Release\net8.0-windows\win-x64\publish\GoogleAISidebar.exe

if exist "%NATIVE_EXE%" (
    start "" "%NATIVE_EXE%"
    exit /b 0
)

echo Native executable not found at:
echo   %NATIVE_EXE%
echo Building with dotnet publish...
cd /d "%SCRIPT_DIR%"
"%LOCALAPPDATA%\Microsoft\dotnet\dotnet.exe" publish GoogleAISidebar\GoogleAISidebar.csproj -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true
if errorlevel 1 (
    echo Failed to build GoogleAISidebar.
    pause
    exit /b 1
)
start "" "%NATIVE_EXE%"
