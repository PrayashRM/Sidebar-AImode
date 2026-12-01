@echo off
setlocal
set SCRIPT_DIR=%~dp0
set DOTNET_EXE=%LOCALAPPDATA%\Microsoft\dotnet\dotnet.exe
set PUBLISH_EXE=%SCRIPT_DIR%GoogleAISidebar\bin\Release\net8.0-windows\win-x64\publish\GoogleAISidebar.exe

if not exist "%DOTNET_EXE%" (
    set DOTNET_EXE=dotnet
)

echo Stopping any running GoogleAISidebar.exe...
taskkill /IM GoogleAISidebar.exe /F >nul 2>&1
ping -n 2 127.0.0.1 >nul

echo Building and publishing Release...
"%DOTNET_EXE%" publish "%SCRIPT_DIR%GoogleAISidebar\GoogleAISidebar.csproj" -c Release -r win-x64 --self-contained false
if errorlevel 1 (
    echo Build FAILED!
    exit /b 1
)

echo Launching GoogleAISidebar.exe...
start "" "%PUBLISH_EXE%"
echo Done!
