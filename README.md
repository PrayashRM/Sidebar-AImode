# Google AI Sidebar

A lightweight, system-wide desktop sidebar application for Windows that loads Google Search AI Mode (`https://www.google.com/search?udm=50`) and can be toggled globally from anywhere in the OS, even when no browser is open.

## Features

- **System-Wide Sidebar**: Docks cleanly to the left edge of the primary monitor
- **Global Hotkeys**: Toggle visibility with `Alt + Space`, or toggle **Keep Open** with `Alt + P`
- **Precision Edge Trigger**: Hovering the middle (`20%–80%`) of the left edge auto-opens the sidebar; moving away auto-hides it (pauses while actively focused/typing)
- **Persistent Storage**: Google login sessions and AI chat history persist across restarts
- **Custom Top Bar**: Dark-mode header with drag, reload, pin, and hide controls
- **System Tray Integration**: Persistent tray icon with menu options
- **Multi-Monitor Aware**: Adjusts for Windows taskbar automatically

## Tech Stack

| Component | Library | Purpose |
|-----------|---------|---------|
| WebView | `pywebview` (edgechromium backend) | Native Windows web rendering via WebView2 |
| System Tray | `pystray` | Windows notification area icon |
| Icons | `Pillow` | Generating tray icon images |
| Hotkeys | `keyboard` | Global keyboard shortcut registration |
| Display | `screeninfo` | Multi-monitor awareness |
| Packaging | `PyInstaller` | Standalone .exe build |

## Installation

### Prerequisites

1. **Windows 10 or later** with WebView2 runtime installed
   - If WebView2 is not installed, download it from: https://aka.ms/latestWebView2Runtime
2. **Python 3.8 or later**

### Install Dependencies

```powershell
# Clone or download the project, then:
cd google_ai_sidebar
pip install -r requirements.txt
```

### Development Setup

```powershell
# Install with development dependencies
pip install -r requirements.txt
pip install pytest  # Optional: for testing
```

## Usage

### Running from Source

```powershell
python main.py
```

### Using the Hotkey

Press `Alt + Space` anywhere in Windows to toggle the sidebar visibility, or `Alt + P` to pin/unpin **Keep Open** mode.

### System Tray Menu

Right-click the tray icon (in the notification area) for options:

- **Toggle Sidebar (Alt+Space)** - Show/hide the sidebar
- **Reload Google** - Refresh the current page and reset to google.com
- **Quit** - Exit the application

## Building the Standalone Executable

### Quick Build

```powershell
# Build release version (no console window, single file)
python -m PyInstaller --noconsole --onefile --name GoogleAI_Sidebar main.py
```

### Using the Spec File

For a more optimized build:

```powershell
python -m PyInstaller GoogleAI_Sidebar.spec
```

### Build Options Explained

| Option | Description |
|--------|-------------|
| `--noconsole` | No console window (GUI application) |
| `--onefile` | Single executable file |
| `--windowed` | Alias for `--noconsole` |
| `--icon=icon.ico` | Custom application icon |
| `--clean` | Clean build cache |
| `--add-data` | Include additional data files |

### Distribution

After building, the executable will be in the `dist/` folder:
- `GoogleAI_Sidebar.exe` - Standalone executable

Copy this file to any Windows machine and run it directly.

## Project Structure

```
google_ai_sidebar/
├── main.py              # Main application code
├── requirements.txt   # Python dependencies
├── GoogleAI_Sidebar.spec  # PyInstaller build configuration
├── build_exe.bat      # Windows build script
├── run.bat            # Windows run script
└── README.md          # This documentation
```

## Configuration

### Storage Location

User data is stored in:
```
%USERPROFILE%\.google_ai_sidebar\
├── webdata/           # WebView2 persistent storage (cookies, cache)
└── icon.png           # Tray icon image
```

### Persistent Data

- **Cookies**: Maintains Google login sessions
- **Cache**: Local storage for faster page loads
- **Web Data**: IndexedDB, localStorage, etc.

## Troubleshooting

### Windows Hotkey Permission Issues

If `Alt + Space` doesn't work:

1. **Run as Administrator**
   - Right-click the executable → "Run as administrator"
   - This ensures the hotkey can be registered system-wide

2. **Keyboard Driver Conflicts**
   - Some keyboard/mouse utilities (Logitech Options, Microsoft Mouse and Keyboard Center) may block global hotkeys
   - Try disabling these tools temporarily or add an exception

3. **Antivirus False Positives**
   - Some antivirus software may block keyboard hooks
   - Add an exception for `GoogleAI_Sidebar.exe` in your antivirus settings

4. **Check if Key is Captured**
   - Press `Win + R` to open Run dialog
   - Type `ms-settings:keyboard` to check keyboard settings
   - Ensure no other app is using `Alt + Space`

### WebView2 Not Found

If you see an error about WebView2 runtime:

1. Download and install the WebView2 runtime:
   - Evergreen installer: https://go.microsoft.com/fwlink/p/?LinkId=2124703
   - Standalone installer: https://developer.microsoft.com/en-us/microsoft-edge/webview2/

2. The Evergreen installer is recommended for most users

### Sidebar Appears Off-Screen

If the sidebar doesn't appear correctly:

1. Check for multiple monitors and taskbar configurations
2. The sidebar positions itself based on the primary monitor's working area
3. If using a custom taskbar (fiddler, displayfusion), ensure it's properly detected

### System Tray Not Visible

If the tray icon doesn't appear:

1. Check Windows notification settings:
   - `Settings → Personalization → Notification area → Select which notifications appear on the taskbar`
   - Ensure "Google AI Sidebar" is visible

2. Some "focus assist" modes may hide tray icons

### Cannot Close the Application

If the app won't close via the tray menu:

1. Use Task Manager to end the process
2. Or use the hotkey `Alt + F4` when the sidebar is focused

### Hotkey Not Responding After Minimization

If the hotkey stops working after minimizing:

1. The sidebar automatically re-registers the hotkey when shown
2. Try pressing the hotkey multiple times
3. Or use the tray menu to toggle

## Development Notes

### Building for Distribution

1. **Test locally first** before building:
   ```powershell
   python main.py
   ```

2. **Build the executable**:
   ```powershell
   pyinstaller --noconsole --onefile main.py
   ```

3. **Test the built executable**:
   - Copy from `dist/GoogleAI_Sidebar.exe`
   - Run on a clean Windows machine to verify

### Code Signing (Optional)

For distribution, consider code signing:

```powershell
# After building, sign the executable
signtool sign /f certificate.pfx /p password dist/GoogleAI_Sidebar.exe
```

## Technical Details

### Architecture

```
┌─────────────────────────────────────────┐
│  System Tray (pystray)                  │
│  ┌───────────────────────────────────┐  │
│  │  WebView2 Surface (pywebview)     │  │
│  │  ┌─────────────────────────────┐  │  │
│  │  │  Google.com (WebView2)      │  │  │
│  │  │  [Injected Header Bar]      │  │  │
│  │  └─────────────────────────────┘  │  │
│  └───────────────────────────────────┘  │
└─────────────────────────────────────────┘

Hotkey Thread (keyboard)
    │
    └──► toggle_sidebar() ► window.show()/hide()
```

### Window Positioning Logic

1. Gets primary monitor dimensions via `screeninfo`
2. Calculates Windows taskbar height via Win32 API
3. Positions sidebar at: `(monitor_width - sidebar_width, 0)`
4. Adjusts Y position to avoid taskbar overlap
5. Sets `frameless=True, on_top=True` for always-on-top behavior

### Session Persistence

- WebView2 storage path: `~/.google_ai_sidebar/webdata/`
- User agent spoofing: Chrome 120 on Windows 10
- Private mode disabled for session persistence
- All cookies and local storage survive app restarts

## License

This project is provided as-is for personal use.

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Submit a pull request

## Version History

- **v1.0.0** - Initial release with basic sidebar functionality

---