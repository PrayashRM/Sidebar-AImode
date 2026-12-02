# Google AI Sidebar

A lightweight, native Windows desktop sidebar for **Google Search AI Mode** (`https://www.google.com/search?udm=50`), built with **C# (.NET 8), WPF, and Microsoft Edge WebView2**.

## Features

- **Native Speed & Low Overhead**: Uses Windows' built-in WebView2 runtime and Win32 APIs (`RegisterHotKey`, `SetWindowPos`, `AttachThreadInput`, `WS_EX_TOOLWINDOW`).
- **Hidden from Taskbar & Alt+Tab**: Runs cleanly in the Windows System Tray (`NotifyIcon`).
- **Edge-Hover Auto-Show / Auto-Hide**: Touch the configured screen edge (`Middle 20%–80%` or `Full Height`) to slide open; move away to auto-hide (pauses while typing/focused).
- **Global Hotkeys**:
  - `Alt + Space` — Toggle sidebar visibility (auto-focuses the AI prompt box).
  - `Alt + P` — Toggle **Keep Open** (`📍 Auto` ↔ `📌 Pinned`).
- **Interactive 3-Side Resize**: Open **⚙ Settings → Resize Sidebar** to resize Top, Bottom, and Inner Side with arrow handles.
- **Left or Right Docking**: Switch sides live in **⚙ Settings**.
- **Persistent Session**: Cookies, login, chat URL, and settings are stored in `%LocalAppData%\GoogleAISidebar`.

## How to Run

### Quick Launch
Double-click **`run.bat`** or run from PowerShell:
```powershell
.\run.bat
```

### Direct Executable
```powershell
.\GoogleAISidebar\bin\Release\net8.0-windows\win-x64\publish\GoogleAISidebar.exe
```

### Rebuild from Source
Requires **.NET 8 Desktop SDK** and **WebView2 Runtime**:
```powershell
.\build_exe.bat
```

## Project Structure

```text
google_ai_sidebar/
├── GoogleAISidebar/
│   ├── GoogleAISidebar.csproj   # .NET 8 WPF + WebView2 project
│   ├── App.xaml / App.xaml.cs   # Single-instance Mutex & System Tray
│   ├── MainWindow.xaml / .cs    # Title bar, WebView2, animations, Settings & Resize
│   ├── Win32Helper.cs           # P/Invoke (RegisterHotKey, ForceToFront, WorkingArea)
│   ├── EdgeTriggerService.cs    # Isolated edge-hover auto-show/hide service
│   └── SettingsManager.cs       # %LocalAppData%\GoogleAISidebar persistence
├── run.bat                      # Launch the published sidebar
├── build_exe.bat                # Build & publish Release win-x64 executable
└── README.md
```
