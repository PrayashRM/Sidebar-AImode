#!/usr/bin/env python3
"""
Google AI Sidebar - System-wide desktop sidebar for Windows.
Docks to the right edge of the primary monitor and loads Google Search AI Mode.
Toggled globally with Alt + Space via native Win32 RegisterHotKey.
"""

import ctypes
import json
import platform
import sys
import threading
import time
from pathlib import Path

import pystray
import webview
from PIL import Image, ImageDraw

if platform.system() == "Windows":
    import winreg
    from ctypes import wintypes

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
APP_TITLE = "Google AI Mode"
GOOGLE_AI_URL = "https://www.google.com/search?udm=50"
STORAGE_PATH = Path.home() / ".google_ai_sidebar"
LAST_URL_FILE = STORAGE_PATH / "last_url.txt"
SETTINGS_FILE = STORAGE_PATH / "settings.json"
STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_REG_NAME = "GoogleAI_Sidebar"

HOTKEY_ID = 1
HOTKEY_PIN_ID = 2
HOTKEY_DEBOUNCE_SEC = 0.2
OPEN_GRACE_SEC = 1.2
EDGE_VERTICAL_TOP_RATIO = 0.20
EDGE_VERTICAL_BOTTOM_RATIO = 0.80
HIDE_COOLDOWN_SEC = 0.6

DEFAULT_SETTINGS = {
    "dock_side": "left",
    "sidebar_width": 420,
    "auto_hide_enabled": True,
    "edge_zone": "middle",
    "edge_trigger_px": 3,
    "hover_open_delay_ms": 90,
    "leave_hide_delay_ms": 400,
    "pause_while_focused": True,
    "toggle_hotkey": "alt+space",
    "pin_hotkey": "alt+p",
    "start_minimized": False,
    "launch_on_startup": False,
    "resume_last_chat": True,
    "home_url": GOOGLE_AI_URL,
}

# Win32 constants
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
VK_SPACE = 0x20
VK_P = 0x50
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_APP_RELOAD_HOTKEYS = 0x8001
SW_SHOW = 5
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_ASYNCWINDOWPOS = 0x4000

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

# ---------------------------------------------------------------------------
# Global state
# ---------------------------------------------------------------------------
_window = None
_tray_icon = None
_hwnd = None
_instance_mutex = None
_hk_thread_id = None
_is_visible = True
_is_pinned = True
_auto_hide_enabled = True
_is_resizing = False
_settings_open = False
_cursor_entered = False
_sidebar_interacted = False
_shown_at = time.monotonic()
_hidden_at = 0.0
_quitting = False
_last_hotkey_ts = 0.0
_last_pin_hotkey_ts = 0.0
_state_lock = threading.Lock()
_settings = dict(DEFAULT_SETTINGS)


# ---------------------------------------------------------------------------
# Settings persistence, validation, and Windows startup
# ---------------------------------------------------------------------------
def _clamp_int(value, low, high, fallback):
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return fallback


def _sanitize_settings(raw):
    """Merge raw dict with DEFAULT_SETTINGS and clamp all values safely."""
    merged = dict(DEFAULT_SETTINGS)
    if isinstance(raw, dict):
        merged.update(raw)

    merged["dock_side"] = "right" if str(merged.get("dock_side")).lower() == "right" else "left"
    merged["sidebar_width"] = _clamp_int(merged.get("sidebar_width"), 320, 600, 420)
    merged["auto_hide_enabled"] = bool(merged.get("auto_hide_enabled", True))
    merged["edge_zone"] = "full" if str(merged.get("edge_zone")).lower() == "full" else "middle"
    merged["edge_trigger_px"] = _clamp_int(merged.get("edge_trigger_px"), 2, 10, 3)
    merged["hover_open_delay_ms"] = _clamp_int(merged.get("hover_open_delay_ms"), 30, 300, 90)
    merged["leave_hide_delay_ms"] = _clamp_int(merged.get("leave_hide_delay_ms"), 150, 1000, 400)
    merged["pause_while_focused"] = bool(merged.get("pause_while_focused", True))

    toggle_hk = str(merged.get("toggle_hotkey") or "alt+space").strip().lower()
    pin_hk = str(merged.get("pin_hotkey") or "alt+p").strip().lower()
    merged["toggle_hotkey"] = toggle_hk if _parse_hotkey(toggle_hk) else "alt+space"
    merged["pin_hotkey"] = pin_hk if _parse_hotkey(pin_hk) else "alt+p"

    merged["start_minimized"] = bool(merged.get("start_minimized", False))
    merged["launch_on_startup"] = bool(merged.get("launch_on_startup", False))
    merged["resume_last_chat"] = bool(merged.get("resume_last_chat", True))

    home_url = str(merged.get("home_url") or GOOGLE_AI_URL).strip()
    if not home_url.startswith(("https://", "http://")):
        home_url = GOOGLE_AI_URL
    merged["home_url"] = home_url
    return merged


def _parse_hotkey(spec):
    """Parse 'alt+space' or 'ctrl+shift+p' into (modifiers, vk_code), or None."""
    if not spec or not isinstance(spec, str):
        return None
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    if not parts:
        return None

    mods = MOD_NOREPEAT
    key_token = None
    mod_map = {
        "alt": MOD_ALT,
        "ctrl": MOD_CONTROL,
        "control": MOD_CONTROL,
        "shift": MOD_SHIFT,
        "win": MOD_WIN,
    }
    for part in parts:
        if part in mod_map:
            mods |= mod_map[part]
        elif key_token is None:
            key_token = part
        else:
            return None

    if not key_token or mods == MOD_NOREPEAT:
        return None

    special_vk = {
        "space": 0x20,
        "tab": 0x09,
        "enter": 0x0D,
        "esc": 0x1B,
        "escape": 0x1B,
        "grave": 0xC0,
        "`": 0xC0,
    }
    if key_token in special_vk:
        return mods, special_vk[key_token]
    if len(key_token) == 1 and ("a" <= key_token <= "z" or "0" <= key_token <= "9"):
        return mods, ord(key_token.upper())
    if key_token.startswith("f") and key_token[1:].isdigit():
        num = int(key_token[1:])
        if 1 <= num <= 12:
            return mods, 0x70 + (num - 1)
    return None


def _sync_windows_startup(enabled):
    """Add or remove the Windows HKCU Run entry for Launch on Startup."""
    if platform.system() != "Windows":
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}"'
                else:
                    exe = Path(sys.executable)
                    pythonw = exe.with_name("pythonw.exe")
                    runner = pythonw if pythonw.exists() else exe
                    cmd = f'"{runner}" "{Path(__file__).resolve()}"'
                winreg.SetValueEx(key, STARTUP_REG_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, STARTUP_REG_NAME)
                except FileNotFoundError:
                    pass
    except Exception:
        pass


def load_settings():
    """Load settings from disk (falling back to defaults)."""
    global _settings, _auto_hide_enabled
    raw = {}
    try:
        if SETTINGS_FILE.exists():
            raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        raw = {}
    _settings = _sanitize_settings(raw)
    _auto_hide_enabled = _settings["auto_hide_enabled"]
    return dict(_settings)


def save_settings(new_data, apply_live=True):
    """Validate, persist, and apply settings live."""
    global _settings, _auto_hide_enabled
    prev = dict(_settings)
    updated = _sanitize_settings(new_data)
    _settings = updated
    _auto_hide_enabled = updated["auto_hide_enabled"]

    try:
        STORAGE_PATH.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(updated, indent=2), encoding="utf-8")
    except Exception:
        pass

    _sync_windows_startup(updated["launch_on_startup"])

    if apply_live and _window is not None and not _quitting:
        _sync_pin_button_ui(not _auto_hide_enabled)
        _sync_resizer_ui(updated["dock_side"])
        if (
            updated["dock_side"] != prev.get("dock_side")
            or updated["sidebar_width"] != prev.get("sidebar_width")
        ):
            threading.Timer(0.05, snap_to_edge).start()
        if (
            updated["toggle_hotkey"] != prev.get("toggle_hotkey")
            or updated["pin_hotkey"] != prev.get("pin_hotkey")
        ):
            if platform.system() == "Windows" and _hk_thread_id:
                try:
                    ctypes.windll.user32.PostThreadMessageW(
                        _hk_thread_id, WM_APP_RELOAD_HOTKEYS, 0, 0
                    )
                except Exception:
                    pass
    return dict(_settings)


def reset_settings():
    """Restore all settings to defaults and apply immediately."""
    return save_settings(dict(DEFAULT_SETTINGS), apply_live=True)


# ---------------------------------------------------------------------------
# DPI & Screen geometry (primary monitor work area excludes the taskbar)
# ---------------------------------------------------------------------------
def _enable_dpi_awareness():
    """Ensure Win32 APIs and WinForms use consistent DPI-aware coordinates."""
    if platform.system() != "Windows":
        return
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _get_dpi_scale():
    """Return the system DPI scale factor (1.0 at 96 DPI)."""
    if platform.system() != "Windows":
        return 1.0
    try:
        dpi = ctypes.windll.user32.GetDpiForSystem()
        if dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def get_sidebar_geometry():
    """Return logical (x, y, width, height) for the configured dock side.

    pywebview 6.x on Windows expects logical (96-DPI) coordinates and
    multiplies them by the monitor DPI scale internally.
    """
    scale = _get_dpi_scale()
    target_w = int(_settings.get("sidebar_width", 420))
    dock_side = _settings.get("dock_side", "left")

    if platform.system() == "Windows":
        try:
            user32 = ctypes.windll.user32
            rect = wintypes.RECT()
            SPI_GETWORKAREA = 0x0030
            if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
                work_left = rect.left / scale
                work_top = rect.top / scale
                work_right = rect.right / scale
                work_width = (rect.right - rect.left) / scale
                work_height = (rect.bottom - rect.top) / scale
                sidebar_w = min(target_w, max(320, int(work_width * 0.45)))
                x = int(round(work_right - sidebar_w)) if dock_side == "right" else int(round(work_left))
                y = int(round(work_top))
                return x, y, int(sidebar_w), int(round(work_height))
        except Exception:
            pass

    # Lazy fallback to screeninfo only if Win32 API fails
    from screeninfo import get_monitors

    monitors = get_monitors()
    if not monitors:
        return 0, 0, target_w, 720

    primary = next((m for m in monitors if getattr(m, "is_primary", False)), monitors[0])
    work_width = primary.width / scale
    work_height = primary.height / scale
    sidebar_w = min(target_w, max(320, int(work_width * 0.45)))
    if dock_side == "right":
        x = int(round((primary.x + primary.width) / scale - sidebar_w))
    else:
        x = int(round(primary.x / scale))
    y = int(round(primary.y / scale))
    return x, y, int(sidebar_w), int(round(work_height))


def _get_hwnd():
    """Cache and return the Win32 HWND for our sidebar window."""
    global _hwnd
    if platform.system() != "Windows":
        return None
    if _hwnd:
        return _hwnd
    try:
        hwnd = ctypes.windll.user32.FindWindowW(None, APP_TITLE)
        if hwnd:
            _hwnd = hwnd
    except Exception:
        pass
    return _hwnd


def _apply_native_window_style():
    """Apply Windows 11 dark mode, rounded corners, and hide from taskbar."""
    if platform.system() != "Windows":
        return
    hwnd = _get_hwnd()
    if not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        new_style = (ex_style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
        if new_style != ex_style:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
            user32.SetWindowPos(
                hwnd,
                0,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
            )
    except Exception:
        pass
    try:
        dwmapi = ctypes.windll.dwmapi
        dark = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark), ctypes.sizeof(dark)
        )
        corner = ctypes.c_int(DWMWCP_ROUND)
        dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner)
        )
    except Exception:
        pass


def _focus_window_win32():
    """Bring the sidebar window to the foreground cleanly without blocking."""
    if platform.system() != "Windows":
        return
    hwnd = _get_hwnd()
    if not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, SW_SHOW)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Tray icon (Pillow-generated, no external image file required)
# ---------------------------------------------------------------------------
def create_tray_image():
    img = Image.new("RGB", (64, 64), color=(30, 30, 30))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        (8, 8, 56, 56),
        radius=12,
        fill=(45, 45, 45),
        outline=(100, 150, 255),
        width=3,
    )
    draw.rectangle((24, 16, 32, 48), fill=(100, 150, 255))
    draw.ellipse((36, 22, 48, 34), fill=(100, 150, 255))
    return img


# ---------------------------------------------------------------------------
# Chat URL / session memory helpers
# ---------------------------------------------------------------------------
def _load_initial_url():
    """Restore the last active Google AI Mode URL if enabled and available."""
    home_url = _settings.get("home_url", GOOGLE_AI_URL)
    if not _settings.get("resume_last_chat", True):
        return home_url
    try:
        if LAST_URL_FILE.exists():
            saved = LAST_URL_FILE.read_text(encoding="utf-8").strip()
            if saved.startswith(("https://www.google.com/", "https://google.com/")):
                return saved
    except Exception:
        pass
    return home_url


def _save_current_url():
    """Persist the current Google URL so restarts resume the active chat."""
    if _window is None:
        return
    try:
        url = _window.get_current_url()
        if url and url.startswith(("https://www.google.com/", "https://google.com/")):
            LAST_URL_FILE.write_text(url, encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Sidebar control helpers (never hold _state_lock across pywebview UI calls!)
# ---------------------------------------------------------------------------
def _sync_resizer_ui(dock_side):
    """Flip the inner-edge resize handle when dock_side changes."""
    if _window is None or _quitting:
        return

    def _run():
        try:
            side_json = json.dumps(dock_side)
            _window.evaluate_js(
                f"window.__sidebarSyncResizer && window.__sidebarSyncResizer({side_json});"
            )
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def _sync_pin_button_ui(keep_open):
    """Update the header pill button asynchronously without blocking caller."""
    if _window is None or _quitting:
        return

    def _run():
        try:
            flag = "true" if keep_open else "false"
            _window.evaluate_js(
                f"window.__sidebarApplyPinVisual && window.__sidebarApplyPinVisual({flag});"
            )
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def show_sidebar(by_hover=False):
    """Show and focus the sidebar without reloading or resetting chat."""
    global _is_visible, _cursor_entered, _sidebar_interacted, _shown_at
    with _state_lock:
        if _window is None or _quitting or _is_visible:
            return
        _is_visible = True
        _cursor_entered = False
        _sidebar_interacted = not by_hover
        _shown_at = time.monotonic()

    try:
        _window.show()
        _shown_at = time.monotonic()
        _apply_native_window_style()
        _focus_window_win32()
    except Exception:
        pass


def hide_sidebar():
    """Hide the sidebar while keeping the WebView2 session and chat in memory."""
    global _is_visible, _sidebar_interacted, _hidden_at
    with _state_lock:
        if _window is None or _quitting or not _is_visible:
            return
        _is_visible = False
        _sidebar_interacted = False
        _hidden_at = time.monotonic()

    try:
        _window.hide()
        _hidden_at = time.monotonic()
    except Exception:
        pass
    threading.Thread(target=_save_current_url, daemon=True).start()


def toggle_sidebar():
    """Show/focus the sidebar if hidden, hide it if visible."""
    with _state_lock:
        if _window is None or _quitting:
            return
        currently_visible = _is_visible

    if currently_visible:
        hide_sidebar()
    else:
        show_sidebar(by_hover=False)


def toggle_auto_hide():
    """Toggle auto-hide when cursor leaves sidebar bounds."""
    global _auto_hide_enabled
    with _state_lock:
        _auto_hide_enabled = not _auto_hide_enabled
        enabled = _auto_hide_enabled
    _sync_pin_button_ui(not enabled)
    return enabled


def _on_hotkey():
    """Debounced global hotkey callback for Alt + Space."""
    global _last_hotkey_ts
    now = time.monotonic()
    if now - _last_hotkey_ts < HOTKEY_DEBOUNCE_SEC:
        return
    _last_hotkey_ts = now
    toggle_sidebar()


def _on_pin_hotkey():
    """Debounced global hotkey callback for Alt + P (Keep Open toggle)."""
    global _last_pin_hotkey_ts, _auto_hide_enabled
    now = time.monotonic()
    if now - _last_pin_hotkey_ts < HOTKEY_DEBOUNCE_SEC:
        return
    _last_pin_hotkey_ts = now

    with _state_lock:
        if _window is None or _quitting:
            return
        was_visible = _is_visible
        if not was_visible:
            _auto_hide_enabled = False
            keep_open = True
        else:
            _auto_hide_enabled = not _auto_hide_enabled
            keep_open = not _auto_hide_enabled

    if not was_visible:
        show_sidebar(by_hover=False)
    _sync_pin_button_ui(keep_open)


def goto_home():
    """Navigate back to configured Home / Google AI Mode URL."""
    if _window is not None and not _quitting:
        try:
            _window.load_url(_settings.get("home_url", GOOGLE_AI_URL))
        except Exception:
            pass


def reload_page():
    """Reload the current page in the sidebar."""
    if _window is not None and not _quitting:
        try:
            _window.evaluate_js("window.location.reload();")
        except Exception:
            pass


def go_back():
    """Navigate back in browser history."""
    if _window is not None and not _quitting:
        try:
            _window.evaluate_js("window.history.back();")
        except Exception:
            pass


def snap_to_edge():
    """Re-dock the sidebar to the configured edge without blocking the UI thread."""
    if _window is None or _quitting:
        return
    x, y, w, h = get_sidebar_geometry()
    hwnd = _get_hwnd()
    if platform.system() == "Windows" and hwnd:
        try:
            scale = _get_dpi_scale()
            ctypes.windll.user32.SetWindowPos(
                hwnd,
                0,
                int(round(x * scale)),
                int(round(y * scale)),
                int(round(w * scale)),
                int(round(h * scale)),
                SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS,
            )
            return
        except Exception:
            pass
    try:
        _window.resize(w, h)
        _window.move(x, y)
    except Exception:
        pass


def resize_sidebar(width_logical):
    """Live-resize sidebar width while keeping it anchored to its docked edge."""
    _settings["sidebar_width"] = _clamp_int(width_logical, 320, 600, 420)
    snap_to_edge()


def finish_resize(width_logical):
    """Persist resized width to settings.json and resume edge auto-hide."""
    global _is_resizing
    _is_resizing = False
    clamped = _clamp_int(width_logical, 320, 600, 420)
    updated = dict(_settings)
    updated["sidebar_width"] = clamped
    save_settings(updated, apply_live=False)


def snap_left():
    """Alias for snap_to_edge()."""
    snap_to_edge()


def toggle_pin():
    """Toggle 'Keep Open' mode (pauses edge auto-hide while pinned).

    Uses thread-safe state instead of pywebview's window.on_top setter,
    which accesses WinForms Control.TopMost cross-thread and can crash.
    """
    global _auto_hide_enabled
    with _state_lock:
        if _window is None or _quitting:
            return False
        _auto_hide_enabled = not _auto_hide_enabled
        keep_open = not _auto_hide_enabled
    return keep_open


def quit_app():
    """Cleanly shut down hotkeys, tray, window, and exit."""
    global _quitting
    _save_current_url()
    with _state_lock:
        if _quitting:
            return
        _quitting = True

    if platform.system() == "Windows" and _hk_thread_id:
        try:
            ctypes.windll.user32.PostThreadMessageW(_hk_thread_id, WM_QUIT, 0, 0)
        except Exception:
            pass

    if _tray_icon is not None:
        try:
            _tray_icon.stop()
        except Exception:
            pass

    if _window is not None:
        try:
            _window.destroy()
        except Exception:
            pass

    if platform.system() == "Windows" and _instance_mutex:
        try:
            ctypes.windll.kernel32.CloseHandle(_instance_mutex)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# JS bridge exposed to the injected top bar
# ---------------------------------------------------------------------------
class SidebarAPI:
    """PyWebView JS API exposed as window.pywebview.api."""

    def hide_sidebar(self):
        toggle_sidebar()

    def toggle_pin(self):
        return toggle_pin()

    def get_pin_state(self):
        return not _auto_hide_enabled

    def goto_home(self):
        goto_home()

    def reload_page(self):
        reload_page()

    def go_back(self):
        go_back()

    def snap_to_edge(self):
        snap_to_edge()

    def get_settings(self):
        return dict(_settings)

    def save_settings(self, data):
        return save_settings(data, apply_live=True)

    def reset_settings(self):
        return reset_settings()

    def set_settings_open(self, is_open):
        global _settings_open
        _settings_open = bool(is_open)

    def set_resizing(self, resizing):
        global _is_resizing
        _is_resizing = bool(resizing)

    def resize_sidebar(self, width):
        resize_sidebar(width)

    def finish_resize(self, width):
        finish_resize(width)

    def mark_interacted(self):
        global _sidebar_interacted
        _sidebar_interacted = True


# ---------------------------------------------------------------------------
# Custom dark top bar injected into the web page (zero-lag, Trusted-Types safe)
# ---------------------------------------------------------------------------
def inject_header():
    """Inject a 32px dark header bar with drag, nav, reload, pin, and hide controls."""
    if _window is None or _quitting:
        return

    js = r"""
(function () {
    function mountHeader() {
        if (!document.body) return;
        if (document.getElementById('google-ai-sidebar-header')) return;

        var header = document.createElement('div');
        header.id = 'google-ai-sidebar-header';
        header.className = 'sidebar-header';
        header.style.cssText = [
            'position: fixed; top: 0; left: 0; width: 100%; height: 32px;',
            'background: #1a1b1e; border-bottom: 1px solid #2b2d31;',
            'display: flex; align-items: center; justify-content: space-between;',
            'padding: 0 10px; z-index: 2147483647; user-select: none;',
            'font-family: "Segoe UI", Arial, sans-serif; font-size: 12px;',
            'color: #e8eaed; box-sizing: border-box; cursor: default;',
        ].join(' ');

        var left = document.createElement('button');
        left.type = 'button';
        left.className = 'sidebar-btn';
        left.title = 'New AI Mode Chat';
        left.style.cssText = [
            'display: inline-flex; align-items: center; gap: 6px;',
            'background: transparent; border: 1px solid transparent;',
            'border-radius: 6px; padding: 3px 7px; margin: 0 0 0 -4px;',
            'cursor: pointer; transition: background 0.15s ease, border-color 0.15s ease;',
        ].join(' ');
        left.addEventListener('mouseenter', function () {
            left.style.background = '#2d2e30';
            left.style.borderColor = '#3c4043';
        });
        left.addEventListener('mouseleave', function () {
            left.style.background = 'transparent';
            left.style.borderColor = 'transparent';
        });
        left.addEventListener('click', function () {
            window.pywebview.api.goto_home();
        });

        var badge = document.createElement('span');
        badge.textContent = '\u2726';
        badge.style.cssText = 'color: #8ab4f8; font-size: 13px; line-height: 1;';

        var title = document.createElement('span');
        title.textContent = 'Google AI Mode';
        title.style.cssText = 'font-weight: 600; color: #e8eaed; letter-spacing: 0.2px; font-size: 12px;';

        left.appendChild(badge);
        left.appendChild(title);

        var controls = document.createElement('div');
        controls.style.cssText = 'display: flex; align-items: center; gap: 6px;';

        function makeBtn(symbol, titleAttr) {
            var b = document.createElement('button');
            b.type = 'button';
            b.className = 'sidebar-btn';
            b.title = titleAttr;
            b.style.cssText = [
                'width: 24px; height: 22px; background: #2d2e30; border: 1px solid #3c4043;',
                'border-radius: 6px; display: inline-flex; align-items: center;',
                'justify-content: center; cursor: pointer; padding: 0; margin: 0;',
                'color: #e8eaed; font-size: 12px; line-height: 1;',
                'transition: background 0.15s ease;',
            ].join(' ');
            var span = document.createElement('span');
            span.textContent = symbol;
            b.appendChild(span);
            b.addEventListener('mouseenter', function () { b.style.background = '#3c4043'; });
            b.addEventListener('mouseleave', function () { b.style.background = '#2d2e30'; });
            return b;
        }

        var pinBtn = document.createElement('button');
        pinBtn.type = 'button';
        pinBtn.className = 'sidebar-btn';
        pinBtn.style.cssText = [
            'height: 22px; background: #2d2e30; border: 1px solid #3c4043;',
            'border-radius: 11px; display: inline-flex; align-items: center;',
            'justify-content: center; gap: 4px; cursor: pointer; padding: 0 9px;',
            'margin: 0; color: #bdc1c6; font-size: 11px; font-weight: 500;',
            'line-height: 1; white-space: nowrap;',
            'transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease;',
        ].join(' ');
        var pinIcon = document.createElement('span');
        var pinLabel = document.createElement('span');
        pinBtn.appendChild(pinIcon);
        pinBtn.appendChild(pinLabel);

        function applyPinVisual(keepOpen) {
            pinIcon.textContent = keepOpen ? '\uD83D\uDCCC' : '\uD83D\uDCCD';
            pinLabel.textContent = keepOpen ? 'Pinned' : 'Auto';
            pinBtn.title = keepOpen
                ? 'Pinned open (Click or Alt+P to Auto-Hide)'
                : 'Auto-hide on mouse leave (Click or Alt+P to Keep Open)';
            pinBtn.style.color = keepOpen ? '#8ab4f8' : '#bdc1c6';
            pinBtn.style.borderColor = keepOpen ? '#8ab4f8' : '#3c4043';
            pinBtn.style.background = keepOpen ? 'rgba(138, 180, 248, 0.16)' : '#2d2e30';
        }
        window.__sidebarApplyPinVisual = applyPinVisual;
        applyPinVisual(false);

        if (window.pywebview && window.pywebview.api && window.pywebview.api.get_pin_state) {
            window.pywebview.api.get_pin_state().then(applyPinVisual).catch(function () {});
        }
        var settingsBtn = makeBtn('\u2699', 'Sidebar Settings');

        controls.appendChild(pinBtn);
        controls.appendChild(settingsBtn);

        header.appendChild(left);
        header.appendChild(controls);

        document.body.insertBefore(header, document.body.firstChild);
        document.documentElement.style.paddingTop = '32px';
        document.documentElement.style.boxSizing = 'border-box';

        settingsBtn.addEventListener('click', function () {
            toggleSettingsDrawer();
        });

        // ---- In-Sidebar Settings Drawer (Trusted-Types safe, zero innerHTML) ----
        var drawer = null;
        var fieldInputs = {};

        function mkEl(tag, css, text) {
            var el = document.createElement(tag);
            if (css) el.style.cssText = css;
            if (text !== undefined) el.textContent = text;
            return el;
        }

        function mkSection(titleText) {
            var sec = mkEl('div', 'margin-bottom: 14px; padding-bottom: 10px; border-bottom: 1px solid #2d2e30;');
            sec.appendChild(mkEl('div', 'font-size: 11px; font-weight: 600; color: #8ab4f8; text-transform: uppercase; letter-spacing: 0.6px; margin-bottom: 8px;', titleText));
            return sec;
        }

        function mkRow(labelText, controlEl) {
            var row = mkEl('div', 'display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 8px;');
            row.appendChild(mkEl('span', 'font-size: 12px; color: #e8eaed; flex: 1;', labelText));
            row.appendChild(controlEl);
            return row;
        }

        function mkSegmented(key, options) {
            var group = mkEl('div', 'display: inline-flex; background: #2d2e30; border: 1px solid #3c4043; border-radius: 6px; padding: 2px; gap: 2px;');
            var currentVal = options[0][0];
            var btns = [];
            function updateActive(val) {
                currentVal = val;
                btns.forEach(function (item) {
                    var active = item.val === currentVal;
                    item.btn.style.background = active ? '#8ab4f8' : 'transparent';
                    item.btn.style.color = active ? '#1a1b1e' : '#bdc1c6';
                    item.btn.style.fontWeight = active ? '600' : '500';
                });
            }
            options.forEach(function (opt) {
                var b = mkEl('button', 'border: none; border-radius: 4px; padding: 4px 12px; font-size: 12px; cursor: pointer;', opt[1]);
                b.type = 'button';
                b.addEventListener('click', function () { updateActive(opt[0]); });
                group.appendChild(b);
                btns.push({ val: opt[0], btn: b });
            });
            updateActive(currentVal);
            fieldInputs[key] = {
                type: 'segmented',
                get: function () { return currentVal; },
                set: function (v) { updateActive(String(v)); },
            };
            return group;
        }

        function mkSelect(key, options) {
            var sel = mkEl('select', 'background: #2d2e30; color: #e8eaed; border: 1px solid #3c4043; border-radius: 4px; padding: 3px 6px; font-size: 12px;');
            options.forEach(function (opt) {
                var o = document.createElement('option');
                o.value = opt[0];
                o.textContent = opt[1];
                sel.appendChild(o);
            });
            fieldInputs[key] = { type: 'value', el: sel };
            return sel;
        }

        function mkToggle(key) {
            var chk = document.createElement('input');
            chk.type = 'checkbox';
            chk.style.cssText = 'width: 15px; height: 15px; accent-color: #8ab4f8; cursor: pointer;';
            fieldInputs[key] = { type: 'checked', el: chk };
            return chk;
        }

        function mkRange(key, min, max, step, unit) {
            var wrap = mkEl('div', 'display: flex; align-items: center; gap: 6px;');
            var inp = document.createElement('input');
            inp.type = 'range';
            inp.min = String(min);
            inp.max = String(max);
            inp.step = String(step);
            inp.style.cssText = 'width: 96px; accent-color: #8ab4f8; cursor: pointer;';
            var valLbl = mkEl('span', 'font-size: 11px; color: #9aa0a6; min-width: 44px; text-align: right;', '');
            inp.addEventListener('input', function () {
                valLbl.textContent = inp.value + unit;
            });
            wrap.appendChild(inp);
            wrap.appendChild(valLbl);
            fieldInputs[key] = { type: 'range', el: inp, valLbl: valLbl, unit: unit };
            return wrap;
        }

        function mkText(key, placeholder) {
            var inp = document.createElement('input');
            inp.type = 'text';
            inp.placeholder = placeholder || '';
            inp.style.cssText = 'width: 150px; background: #2d2e30; color: #e8eaed; border: 1px solid #3c4043; border-radius: 4px; padding: 3px 6px; font-size: 11px;';
            fieldInputs[key] = { type: 'value', el: inp };
            return inp;
        }

        function populateForm(cfg) {
            Object.keys(fieldInputs).forEach(function (k) {
                var f = fieldInputs[k];
                if (f.type === 'checked') {
                    f.el.checked = Boolean(cfg[k]);
                } else if (f.type === 'segmented') {
                    f.set(cfg[k] !== undefined ? cfg[k] : 'left');
                } else if (f.type === 'range') {
                    f.el.value = String(cfg[k]);
                    f.valLbl.textContent = String(cfg[k]) + f.unit;
                } else {
                    f.el.value = cfg[k] !== undefined ? String(cfg[k]) : '';
                }
            });
        }

        function collectForm() {
            var data = {};
            Object.keys(fieldInputs).forEach(function (k) {
                var f = fieldInputs[k];
                if (f.type === 'checked') {
                    data[k] = f.el.checked;
                } else if (f.type === 'segmented') {
                    data[k] = f.get();
                } else if (f.type === 'range') {
                    data[k] = Number(f.el.value);
                } else {
                    data[k] = f.el.value;
                }
            });
            return data;
        }

        function ensureDrawer() {
            if (drawer && document.body.contains(drawer)) return drawer;
            drawer = mkEl('div', [
                'position: fixed; top: 32px; left: 0; right: 0; bottom: 0;',
                'background: #1a1b1e; color: #e8eaed; z-index: 2147483646;',
                'display: none; flex-direction: column; font-family: "Segoe UI", Arial, sans-serif;',
            ].join(' '));
            drawer.id = 'google-ai-sidebar-settings';

            var topRow = mkEl('div', 'display: flex; align-items: center; justify-content: space-between; padding: 10px 14px; border-bottom: 1px solid #2d2e30;');
            topRow.appendChild(mkEl('span', 'font-size: 13px; font-weight: 600; color: #ffffff;', 'Sidebar Settings'));
            var closeX = mkEl('button', 'background: transparent; border: none; color: #9aa0a6; font-size: 15px; cursor: pointer; padding: 2px 6px;', '\u2715');
            closeX.type = 'button';
            closeX.addEventListener('click', function () { toggleSettingsDrawer(false); });
            topRow.appendChild(closeX);

            var body = mkEl('div', 'flex: 1; overflow-y: auto; padding: 12px 14px;');

            var s1 = mkSection('Position & Size');
            s1.appendChild(mkRow('Sidebar & Trigger Side', mkSegmented('dock_side', [['left', 'Left'], ['right', 'Right']])));
            s1.appendChild(mkRow('Sidebar Width', mkRange('sidebar_width', 320, 600, 10, 'px')));
            body.appendChild(s1);

            var s2 = mkSection('Edge Hover & Auto-Hide');
            s2.appendChild(mkRow('Edge Auto-Show / Hide', mkToggle('auto_hide_enabled')));
            s2.appendChild(mkRow('Trigger Zone', mkSelect('edge_zone', [['middle', 'Middle (20%-80%)'], ['full', 'Full Height']])));
            s2.appendChild(mkRow('Edge Trigger Width', mkRange('edge_trigger_px', 2, 10, 1, 'px')));
            s2.appendChild(mkRow('Hover Open Delay', mkRange('hover_open_delay_ms', 30, 300, 10, 'ms')));
            s2.appendChild(mkRow('Leave Hide Delay', mkRange('leave_hide_delay_ms', 150, 1000, 50, 'ms')));
            s2.appendChild(mkRow('Pause While Typing', mkToggle('pause_while_focused')));
            body.appendChild(s2);

            var s3 = mkSection('Shortcuts & Startup');
            s3.appendChild(mkRow('Toggle Shortcut', mkText('toggle_hotkey', 'alt+space')));
            s3.appendChild(mkRow('Keep Open Shortcut', mkText('pin_hotkey', 'alt+p')));
            s3.appendChild(mkRow('Start Minimized', mkToggle('start_minimized')));
            s3.appendChild(mkRow('Launch on Startup', mkToggle('launch_on_startup')));
            body.appendChild(s3);

            var s4 = mkSection('Session & Memory');
            s4.style.borderBottom = 'none';
            s4.appendChild(mkRow('Resume Last Chat', mkToggle('resume_last_chat')));
            s4.appendChild(mkRow('Home / AI URL', mkText('home_url', 'https://www.google.com/search?udm=50')));
            body.appendChild(s4);

            var footer = mkEl('div', 'display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 10px 14px; border-top: 1px solid #2d2e30; background: #1f2024;');
            var resetBtn = mkEl('button', 'background: #2d2e30; color: #f28b82; border: 1px solid #5f3838; border-radius: 6px; padding: 6px 10px; font-size: 12px; cursor: pointer;', 'Reset Defaults');
            resetBtn.type = 'button';

            var rightBtns = mkEl('div', 'display: flex; gap: 6px;');
            var cancelBtn = mkEl('button', 'background: #2d2e30; color: #e8eaed; border: 1px solid #3c4043; border-radius: 6px; padding: 6px 10px; font-size: 12px; cursor: pointer;', 'Close');
            cancelBtn.type = 'button';
            var saveBtn = mkEl('button', 'background: #8ab4f8; color: #1a1b1e; border: none; border-radius: 6px; padding: 6px 12px; font-size: 12px; font-weight: 600; cursor: pointer;', 'Save & Apply');
            saveBtn.type = 'button';

            resetBtn.addEventListener('click', async function () {
                try {
                    var defaults = await window.pywebview.api.reset_settings();
                    populateForm(defaults);
                } catch (_) {}
            });
            cancelBtn.addEventListener('click', function () {
                toggleSettingsDrawer(false);
            });
            saveBtn.addEventListener('click', async function () {
                try {
                    var saved = await window.pywebview.api.save_settings(collectForm());
                    populateForm(saved);
                    toggleSettingsDrawer(false);
                } catch (_) {}
            });

            rightBtns.appendChild(cancelBtn);
            rightBtns.appendChild(saveBtn);
            footer.appendChild(resetBtn);
            footer.appendChild(rightBtns);

            drawer.appendChild(topRow);
            drawer.appendChild(body);
            drawer.appendChild(footer);
            document.body.appendChild(drawer);
            return drawer;
        }

        async function toggleSettingsDrawer(forceState) {
            var d = ensureDrawer();
            var isOpen = d.style.display === 'flex';
            var nextOpen = typeof forceState === 'boolean' ? forceState : !isOpen;
            if (nextOpen) {
                try {
                    var cfg = await window.pywebview.api.get_settings();
                    populateForm(cfg);
                } catch (_) {}
                d.style.display = 'flex';
            } else {
                d.style.display = 'none';
            }
            if (window.pywebview && window.pywebview.api && window.pywebview.api.set_settings_open) {
                window.pywebview.api.set_settings_open(nextOpen);
            }
        }
        window.__sidebarOpenSettings = toggleSettingsDrawer;

        // ---- Inner-Edge Drag-to-Resize Handle ----
        var resizer = document.getElementById('google-ai-sidebar-resizer');
        if (!resizer) {
            resizer = document.createElement('div');
            resizer.id = 'google-ai-sidebar-resizer';
            resizer.title = 'Drag to resize width';
            resizer.style.cssText = [
                'position: fixed; top: 32px; bottom: 0; width: 5px;',
                'z-index: 2147483645; cursor: ew-resize; background: transparent;',
                'transition: background 0.12s ease;',
            ].join(' ');
            document.body.appendChild(resizer);
        }

        var currentDockSide = 'left';
        function syncResizerSide(side) {
            currentDockSide = side === 'right' ? 'right' : 'left';
            if (currentDockSide === 'right') {
                resizer.style.left = '0';
                resizer.style.right = 'auto';
            } else {
                resizer.style.right = '0';
                resizer.style.left = 'auto';
            }
        }
        window.__sidebarSyncResizer = syncResizerSide;
        syncResizerSide('left');

        if (window.pywebview && window.pywebview.api && window.pywebview.api.get_settings) {
            window.pywebview.api.get_settings().then(function (cfg) {
                if (cfg && cfg.dock_side) syncResizerSide(cfg.dock_side);
            }).catch(function () {});
        }

        var resizing = false;
        var resizeRaf = false;
        var resizeStartSX = 0;
        var resizeStartW = 420;
        var resizePendingW = 420;
        var resizeLastSentW = null;

        resizer.addEventListener('mouseenter', function () {
            if (!resizing) resizer.style.background = 'rgba(138, 180, 248, 0.45)';
        });
        resizer.addEventListener('mouseleave', function () {
            if (!resizing) resizer.style.background = 'transparent';
        });

        resizer.addEventListener('pointerdown', async function (e) {
            if (e.button !== 0) return;
            e.preventDefault();
            resizer.setPointerCapture(e.pointerId);
            resizing = true;
            resizer.style.background = '#8ab4f8';
            resizeStartSX = e.screenX;
            resizeLastSentW = null;
            if (window.pywebview && window.pywebview.api) {
                window.pywebview.api.set_resizing(true);
                try {
                    var cfg = await window.pywebview.api.get_settings();
                    if (cfg) {
                        currentDockSide = cfg.dock_side === 'right' ? 'right' : 'left';
                        resizeStartW = Number(cfg.sidebar_width) || 420;
                    }
                } catch (_) {}
            }
            resizePendingW = resizeStartW;
        });

        resizer.addEventListener('pointermove', function (e) {
            if (!resizing) return;
            var dpr = window.devicePixelRatio || 1;
            var delta = Math.round((e.screenX - resizeStartSX) / dpr);
            var rawW = currentDockSide === 'right' ? (resizeStartW - delta) : (resizeStartW + delta);
            resizePendingW = Math.max(320, Math.min(600, rawW));
            if (resizeRaf) return;
            resizeRaf = true;
            requestAnimationFrame(function () {
                resizeRaf = false;
                if (!resizing) return;
                if (resizePendingW !== resizeLastSentW) {
                    resizeLastSentW = resizePendingW;
                    if (window.pywebview && window.pywebview.api && window.pywebview.api.resize_sidebar) {
                        window.pywebview.api.resize_sidebar(resizePendingW);
                    }
                }
            });
        });

        function endResize(e) {
            if (!resizing) return;
            resizing = false;
            resizeRaf = false;
            resizer.style.background = 'transparent';
            try { resizer.releasePointerCapture(e.pointerId); } catch (_) {}
            if (window.pywebview && window.pywebview.api && window.pywebview.api.finish_resize) {
                window.pywebview.api.finish_resize(resizePendingW);
            }
            if (fieldInputs && fieldInputs.sidebar_width) {
                fieldInputs.sidebar_width.el.value = String(resizePendingW);
                fieldInputs.sidebar_width.valLbl.textContent = String(resizePendingW) + 'px';
            }
        }

        resizer.addEventListener('pointerup', endResize);
        resizer.addEventListener('pointercancel', endResize);
        pinBtn.addEventListener('click', async function () {
            try {
                var keepOpen = await window.pywebview.api.toggle_pin();
                applyPinVisual(keepOpen);
            } catch (_) {}
        });
    }

    mountHeader();

    if (!window.__sidebarInteractionHook) {
        window.__sidebarInteractionHook = true;
        var markActive = function (e) {
            if (e.target && e.target.closest && e.target.closest('[title^="Hide Sidebar"]')) return;
            if (window.pywebview && window.pywebview.api && window.pywebview.api.mark_interacted) {
                window.pywebview.api.mark_interacted();
            }
        };
        document.addEventListener('pointerdown', markActive, true);
        document.addEventListener('keydown', markActive, true);
    }

    // Lightweight SPA guard (no expensive subtree MutationObserver)
    if (!window.__sidebarHeaderInterval) {
        window.__sidebarHeaderInterval = window.setInterval(function () {
            if (!document.getElementById('google-ai-sidebar-header') || !document.getElementById('google-ai-sidebar-resizer')) {
                mountHeader();
            }
        }, 1200);
    }
})();
    """

    try:
        if hasattr(_window, "evaluate_js"):
            _window.evaluate_js(js)
    except Exception:
        pass


def on_loaded():
    """Callback fired each time the web page finishes loading."""
    _apply_native_window_style()
    inject_header()
    _save_current_url()


def on_closed():
    """Callback fired when the window is closed (e.g. Alt+F4)."""
    quit_app()


# ---------------------------------------------------------------------------
# Edge-hover auto-show & auto-hide monitor
# ---------------------------------------------------------------------------
def _get_work_area_rect(user32):
    """Return physical (left, top, right, bottom) of the primary work area."""
    rect = wintypes.RECT()
    SPI_GETWORKAREA = 0x0030
    if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        return rect.left, rect.top, rect.right, rect.bottom
    return None


def open_settings_panel():
    """Show the sidebar and open the in-app Settings drawer."""
    if not _is_visible:
        show_sidebar(by_hover=False)

    def _open():
        try:
            if _window is not None and not _quitting:
                _window.evaluate_js(
                    "window.__sidebarOpenSettings && window.__sidebarOpenSettings(true);"
                )
        except Exception:
            pass

    threading.Thread(target=_open, daemon=True).start()


def cursor_monitor_loop():
    """Show sidebar when cursor touches configured edge; hide on leave."""
    global _cursor_entered, _is_visible
    if platform.system() != "Windows":
        return

    user32 = ctypes.windll.user32
    pt = wintypes.POINT()
    rect = wintypes.RECT()
    outside_since = None
    edge_since = None

    while not _quitting:
        if not _auto_hide_enabled or _is_resizing or _settings_open:
            outside_since = None
            edge_since = None
            time.sleep(0.12)
            continue

        try:
            got_pt = user32.GetCursorPos(ctypes.byref(pt))
        except Exception:
            time.sleep(0.12)
            continue

        if not got_pt:
            time.sleep(0.12)
            continue

        hwnd = _get_hwnd()
        if hwnd:
            actually_visible = bool(user32.IsWindowVisible(hwnd))
            if actually_visible != _is_visible:
                _is_visible = actually_visible

        now = time.monotonic()
        scale = _get_dpi_scale()
        edge_px = max(2, int(round(_settings.get("edge_trigger_px", 3) * scale)))
        hover_delay = _settings.get("hover_open_delay_ms", 90) / 1000.0
        leave_delay = _settings.get("leave_hide_delay_ms", 400) / 1000.0
        dock_side = _settings.get("dock_side", "left")
        edge_zone = _settings.get("edge_zone", "middle")
        pause_focused = _settings.get("pause_while_focused", True)

        # When hidden: touching the configured edge brings it back
        if not _is_visible:
            outside_since = None
            if now - _hidden_at < HIDE_COOLDOWN_SEC:
                edge_since = None
                time.sleep(0.05)
                continue

            work = _get_work_area_rect(user32)
            if work:
                w_left, w_top, w_right, w_bottom = work
                work_h = w_bottom - w_top
                if edge_zone == "full":
                    band_top = w_top
                    band_bottom = w_bottom + 120
                else:
                    band_top = w_top + int(round(work_h * EDGE_VERTICAL_TOP_RATIO))
                    band_bottom = w_top + int(round(work_h * EDGE_VERTICAL_BOTTOM_RATIO))

                if dock_side == "right":
                    x_hit = w_right - edge_px <= pt.x <= w_right
                else:
                    x_hit = w_left <= pt.x <= w_left + edge_px
                at_edge = x_hit and (band_top <= pt.y <= band_bottom)
            else:
                at_edge = False

            if at_edge:
                if edge_since is None:
                    edge_since = now
                elif now - edge_since >= hover_delay:
                    edge_since = None
                    show_sidebar(by_hover=True)
            else:
                edge_since = None

            time.sleep(0.03)
            continue

        # When visible: leaving sidebar bounds for leave_delay hides it
        edge_since = None
        if not hwnd:
            time.sleep(0.12)
            continue

        try:
            got_rect = user32.GetWindowRect(hwnd, ctypes.byref(rect))
        except Exception:
            time.sleep(0.12)
            continue

        if not got_rect or (rect.right - rect.left) <= 0:
            time.sleep(0.12)
            continue

        inside = (rect.left <= pt.x <= rect.right) and (rect.top <= pt.y <= rect.bottom)
        is_focused = user32.GetForegroundWindow() == hwnd

        if inside:
            _cursor_entered = True
            outside_since = None
        elif pause_focused and is_focused and _sidebar_interacted:
            outside_since = None
        else:
            can_auto_hide = _cursor_entered or (
                (now - _shown_at >= OPEN_GRACE_SEC) and not is_focused
            )
            if can_auto_hide:
                if outside_since is None:
                    outside_since = now
                elif now - outside_since >= leave_delay:
                    outside_since = None
                    hide_sidebar()
            else:
                outside_since = None

        time.sleep(0.06)


# ---------------------------------------------------------------------------
# Native Win32 Global Hotkey Listener (Alt + Space, Alt + P)
# ---------------------------------------------------------------------------
def hotkey_listener():
    global _hk_thread_id
    if platform.system() != "Windows":
        return

    user32 = ctypes.windll.user32
    _hk_thread_id = ctypes.windll.kernel32.GetCurrentThreadId()

    def _register_all():
        t_parsed = _parse_hotkey(_settings.get("toggle_hotkey", "alt+space")) or (MOD_ALT | MOD_NOREPEAT, VK_SPACE)
        p_parsed = _parse_hotkey(_settings.get("pin_hotkey", "alt+p")) or (MOD_ALT | MOD_NOREPEAT, VK_P)
        ok_t = bool(user32.RegisterHotKey(None, HOTKEY_ID, t_parsed[0], t_parsed[1]))
        ok_p = bool(user32.RegisterHotKey(None, HOTKEY_PIN_ID, p_parsed[0], p_parsed[1]))
        return ok_t, ok_p

    def _unregister_all():
        user32.UnregisterHotKey(None, HOTKEY_ID)
        user32.UnregisterHotKey(None, HOTKEY_PIN_ID)

    reg_toggle, _ = _register_all()
    if not reg_toggle:
        try:
            import keyboard

            keyboard.add_hotkey(_settings.get("toggle_hotkey", "alt+space"), _on_hotkey, suppress=False)
            keyboard.add_hotkey(_settings.get("pin_hotkey", "alt+p"), _on_pin_hotkey, suppress=False)
            keyboard.wait()
        except Exception as exc:
            print("[Hotkey] Error:", exc)
        return

    msg = wintypes.MSG()
    try:
        while not _quitting:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            if msg.message == WM_HOTKEY:
                if msg.wParam == HOTKEY_ID:
                    _on_hotkey()
                elif msg.wParam == HOTKEY_PIN_ID:
                    _on_pin_hotkey()
            elif msg.message == WM_APP_RELOAD_HOTKEYS:
                _unregister_all()
                _register_all()
    finally:
        _unregister_all()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def _on_window_ready():
    """Run right after the WebView2 window is created to hide it from taskbar."""
    for _ in range(20):
        if _get_hwnd():
            _apply_native_window_style()
            return
        time.sleep(0.05)


def _acquire_single_instance():
    """Ensure only one sidebar instance runs; focus existing window if already open."""
    global _instance_mutex
    if platform.system() != "Windows":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        user32 = ctypes.windll.user32
        mutex = kernel32.CreateMutexW(None, False, "Local\\GoogleAI_Sidebar_SingleInstance")
        ERROR_ALREADY_EXISTS = 183
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            if mutex:
                kernel32.CloseHandle(mutex)
            hwnd = user32.FindWindowW(None, APP_TITLE)
            if hwnd:
                user32.ShowWindow(hwnd, SW_SHOW)
                user32.SetForegroundWindow(hwnd)
            return False
        _instance_mutex = mutex
    except Exception:
        pass
    return True


def main():
    global _window, _tray_icon, _is_visible

    if not _acquire_single_instance():
        print("[Sidebar] Already running; focused existing instance.")
        return

    _enable_dpi_awareness()
    STORAGE_PATH.mkdir(parents=True, exist_ok=True)
    load_settings()

    start_hidden = bool(_settings.get("start_minimized", False))
    _is_visible = not start_hidden

    x, y, w, h = get_sidebar_geometry()

    menu = pystray.Menu(
        pystray.MenuItem(
            "Toggle Sidebar",
            lambda _icon, _item: toggle_sidebar(),
            default=True,
        ),
        pystray.MenuItem(
            "Auto-Show / Hide at Edge",
            lambda _icon, _item: toggle_auto_hide(),
            checked=lambda _item: _auto_hide_enabled,
        ),
        pystray.MenuItem("New AI Mode Chat", lambda _icon, _item: goto_home()),
        pystray.MenuItem("Snap to Dock Edge", lambda _icon, _item: snap_to_edge()),
        pystray.MenuItem("Settings...", lambda _icon, _item: open_settings_panel()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", lambda _icon, _item: quit_app()),
    )
    _tray_icon = pystray.Icon(APP_TITLE, create_tray_image(), APP_TITLE, menu=menu)

    tray_thread = threading.Thread(target=_tray_icon.run, daemon=True)
    tray_thread.start()

    initial_url = _load_initial_url()
    api = SidebarAPI()
    _window = webview.create_window(
        title=APP_TITLE,
        url=initial_url,
        js_api=api,
        width=w,
        height=h,
        x=x,
        y=y,
        resizable=False,
        hidden=start_hidden,
        frameless=True,
        easy_drag=False,
        on_top=True,
        background_color="#1f1f1f",
        text_select=True,
        zoomable=True,
    )

    _window.events.loaded += on_loaded
    _window.events.closed += on_closed

    hk_thread = threading.Thread(target=hotkey_listener, daemon=True)
    hk_thread.start()

    cursor_thread = threading.Thread(target=cursor_monitor_loop, daemon=True)
    cursor_thread.start()

    try:
        webview.start(
            func=_on_window_ready,
            gui="edgechromium",
            private_mode=False,
            storage_path=str(STORAGE_PATH / "webdata"),
            user_agent=USER_AGENT,
            debug=False,
        )
    except KeyboardInterrupt:
        pass
    finally:
        quit_app()


if __name__ == "__main__":
    main()
