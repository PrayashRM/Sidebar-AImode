#!/usr/bin/env python3
"""
Google AI Sidebar - System-wide desktop sidebar for Windows.
Docks to the right edge of the primary monitor and loads Google Search AI Mode.
Toggled globally with Alt + Space via native Win32 RegisterHotKey.
"""

import ctypes
import platform
import threading
import time
from pathlib import Path

import pystray
import webview
from PIL import Image, ImageDraw

if platform.system() == "Windows":
    from ctypes import wintypes

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
APP_TITLE = "Google AI Mode"
GOOGLE_AI_URL = "https://www.google.com/search?udm=50"
STORAGE_PATH = Path.home() / ".google_ai_sidebar"
LAST_URL_FILE = STORAGE_PATH / "last_url.txt"
SIDEBAR_WIDTH_LOGICAL = 420
HOTKEY_ID = 1
HOTKEY_PIN_ID = 2
HOTKEY_DEBOUNCE_SEC = 0.2
AUTO_HIDE_DELAY_SEC = 0.4
OPEN_GRACE_SEC = 1.2
EDGE_TRIGGER_LOGICAL_PX = 3
EDGE_HOVER_DELAY_SEC = 0.09
EDGE_VERTICAL_TOP_RATIO = 0.20
EDGE_VERTICAL_BOTTOM_RATIO = 0.80
HIDE_COOLDOWN_SEC = 0.6

# Win32 constants
MOD_ALT = 0x0001
MOD_NOREPEAT = 0x4000
VK_SPACE = 0x20
VK_P = 0x50
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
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
SWP_FRAMECHANGED = 0x0020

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
_hk_thread_id = None
_is_visible = True
_is_pinned = True
_auto_hide_enabled = True
_is_dragging = False
_cursor_entered = False
_sidebar_interacted = False
_shown_at = time.monotonic()
_hidden_at = 0.0
_quitting = False
_last_hotkey_ts = 0.0
_last_pin_hotkey_ts = 0.0
_state_lock = threading.Lock()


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
    """Return logical (x, y, width, height) for the left-edge sidebar.

    pywebview 6.x on Windows expects logical (96-DPI) coordinates and
    multiplies them by the monitor DPI scale internally.
    """
    scale = _get_dpi_scale()

    if platform.system() == "Windows":
        try:
            user32 = ctypes.windll.user32
            rect = wintypes.RECT()
            SPI_GETWORKAREA = 0x0030
            if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
                work_left = rect.left / scale
                work_top = rect.top / scale
                work_width = (rect.right - rect.left) / scale
                work_height = (rect.bottom - rect.top) / scale
                sidebar_w = min(SIDEBAR_WIDTH_LOGICAL, max(320, int(work_width * 0.45)))
                x = int(round(work_left))
                y = int(round(work_top))
                return x, y, int(sidebar_w), int(round(work_height))
        except Exception:
            pass

    # Lazy fallback to screeninfo only if Win32 API fails
    from screeninfo import get_monitors

    monitors = get_monitors()
    if not monitors:
        return 0, 0, SIDEBAR_WIDTH_LOGICAL, 720

    primary = next((m for m in monitors if getattr(m, "is_primary", False)), monitors[0])
    work_width = primary.width / scale
    work_height = primary.height / scale
    sidebar_w = min(SIDEBAR_WIDTH_LOGICAL, max(320, int(work_width * 0.45)))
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
    """Restore the last active Google AI Mode URL if available."""
    try:
        if LAST_URL_FILE.exists():
            saved = LAST_URL_FILE.read_text(encoding="utf-8").strip()
            if saved.startswith(("https://www.google.com/", "https://google.com/")):
                return saved
    except Exception:
        pass
    return GOOGLE_AI_URL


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
    """Navigate back to Google AI Mode."""
    if _window is not None and not _quitting:
        try:
            _window.load_url(GOOGLE_AI_URL)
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


def snap_left():
    """Re-dock the sidebar to the left edge of the primary monitor."""
    if _window is None or _quitting:
        return
    x, y, w, h = get_sidebar_geometry()
    try:
        _window.resize(w, h)
        _window.move(x, y)
    except Exception:
        pass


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


# ---------------------------------------------------------------------------
# JS bridge exposed to the injected top bar
# ---------------------------------------------------------------------------
class SidebarAPI:
    """PyWebView JS API exposed as window.pywebview.api."""

    def get_pos(self):
        """Return [x, y] of the window so JS can drag it."""
        if _window is None:
            return [0, 0]
        return [int(_window.x), int(_window.y)]

    def move_window(self, x, y):
        """Move the sidebar window to logical screen coordinates."""
        if _window is not None:
            try:
                _window.move(int(x), int(y))
            except Exception:
                pass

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

    def snap_left(self):
        snap_left()

    def set_dragging(self, dragging):
        global _is_dragging
        _is_dragging = bool(dragging)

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
            'background: #1f1f1f; border-bottom: 1px solid #333333;',
            'display: flex; align-items: center; justify-content: space-between;',
            'padding: 0 8px; z-index: 2147483647; user-select: none;',
            'font-family: "Segoe UI", Arial, sans-serif; font-size: 12px;',
            'color: #e8eaed; box-sizing: border-box; cursor: grab;',
        ].join(' ');

        var left = document.createElement('div');
        left.style.cssText = 'display: flex; align-items: center; gap: 6px; pointer-events: none;';

        var badge = document.createElement('span');
        badge.textContent = '\u2726';
        badge.style.cssText = 'color: #8ab4f8; font-size: 13px; line-height: 1;';

        var title = document.createElement('span');
        title.textContent = 'Google AI Mode';
        title.style.cssText = 'font-weight: 600; color: #ffffff; letter-spacing: 0.2px;';

        left.appendChild(badge);
        left.appendChild(title);

        var controls = document.createElement('div');
        controls.style.cssText = 'display: flex; align-items: center; gap: 4px;';

        function makeBtn(symbol, titleAttr) {
            var b = document.createElement('button');
            b.type = 'button';
            b.className = 'sidebar-btn';
            b.title = titleAttr;
            b.style.cssText = [
                'width: 22px; height: 22px; background: #2d2e30; border: 1px solid #3c4043;',
                'border-radius: 4px; display: inline-flex; align-items: center;',
                'justify-content: center; cursor: pointer; padding: 0; margin: 0;',
                'color: #e8eaed; font-size: 12px; line-height: 1;',
            ].join(' ');
            var span = document.createElement('span');
            span.textContent = symbol;
            b.appendChild(span);
            b.addEventListener('mouseenter', function () { b.style.background = '#3c4043'; });
            b.addEventListener('mouseleave', function () { b.style.background = '#2d2e30'; });
            return b;
        }

        var backBtn = makeBtn('\u2190', 'Back');
        var reloadBtn = makeBtn('\u21bb', 'Reload Page');
        var homeBtn = makeBtn('\u2726', 'New AI Mode Chat');

        var pinBtn = document.createElement('button');
        pinBtn.type = 'button';
        pinBtn.className = 'sidebar-btn';
        pinBtn.style.cssText = [
            'height: 22px; background: #2d2e30; border: 1px solid #3c4043;',
            'border-radius: 11px; display: inline-flex; align-items: center;',
            'justify-content: center; gap: 4px; cursor: pointer; padding: 0 8px;',
            'margin: 0; color: #bdc1c6; font-size: 11px; font-weight: 500;',
            'line-height: 1; white-space: nowrap;',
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
        var hideBtn = makeBtn('\u2014', 'Hide Sidebar (Alt + Space)');

        controls.appendChild(backBtn);
        controls.appendChild(reloadBtn);
        controls.appendChild(homeBtn);
        controls.appendChild(pinBtn);
        controls.appendChild(hideBtn);

        header.appendChild(left);
        header.appendChild(controls);

        document.body.insertBefore(header, document.body.firstChild);
        document.documentElement.style.paddingTop = '32px';
        document.documentElement.style.boxSizing = 'border-box';

        backBtn.addEventListener('click', function () {
            window.pywebview.api.go_back();
        });
        reloadBtn.addEventListener('click', function () {
            window.pywebview.api.reload_page();
        });
        homeBtn.addEventListener('click', function () {
            window.pywebview.api.goto_home();
        });
        hideBtn.addEventListener('click', function () {
            window.pywebview.api.hide_sidebar();
        });
        pinBtn.addEventListener('click', async function () {
            try {
                var keepOpen = await window.pywebview.api.toggle_pin();
                applyPinVisual(keepOpen);
            } catch (_) {}
        });

        header.addEventListener('dblclick', function (e) {
            if (e.target.closest('.sidebar-btn')) return;
            window.pywebview.api.snap_left();
        });

        // Throttled pointer-captured window drag (max 1 IPC call per animation frame)
        var dragging = false;
        var rafPending = false;
        var startSX = 0, startSY = 0, winX = 0, winY = 0;
        var pendingX = 0, pendingY = 0, lastSentX = null, lastSentY = null;

        header.addEventListener('pointerdown', async function (e) {
            if (e.button !== 0 || e.target.closest('.sidebar-btn')) return;
            e.preventDefault();
            header.setPointerCapture(e.pointerId);
            window.pywebview.api.set_dragging(true);
            var pos = await window.pywebview.api.get_pos();
            winX = pos[0];
            winY = pos[1];
            startSX = e.screenX;
            startSY = e.screenY;
            lastSentX = winX;
            lastSentY = winY;
            dragging = true;
            header.style.cursor = 'grabbing';
        });

        header.addEventListener('pointermove', function (e) {
            if (!dragging) return;
            pendingX = Math.round(winX + (e.screenX - startSX));
            pendingY = Math.round(winY + (e.screenY - startSY));
            if (rafPending) return;
            rafPending = true;
            requestAnimationFrame(function () {
                rafPending = false;
                if (!dragging) return;
                if (pendingX !== lastSentX || pendingY !== lastSentY) {
                    lastSentX = pendingX;
                    lastSentY = pendingY;
                    window.pywebview.api.move_window(pendingX, pendingY);
                }
            });
        });

        function stopDrag(e) {
            if (!dragging) return;
            dragging = false;
            rafPending = false;
            header.style.cursor = 'grab';
            window.pywebview.api.set_dragging(false);
            try { header.releasePointerCapture(e.pointerId); } catch (_) {}
        }

        header.addEventListener('pointerup', stopDrag);
        header.addEventListener('pointercancel', stopDrag);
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
            if (!document.getElementById('google-ai-sidebar-header')) {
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


def cursor_monitor_loop():
    """Show sidebar when cursor touches the left edge middle band; hide on leave."""
    global _cursor_entered, _is_visible
    if platform.system() != "Windows":
        return

    user32 = ctypes.windll.user32
    pt = wintypes.POINT()
    rect = wintypes.RECT()
    outside_since = None
    edge_since = None
    edge_px = max(3, int(round(EDGE_TRIGGER_LOGICAL_PX * _get_dpi_scale())))

    while not _quitting:
        if not _auto_hide_enabled or _is_dragging:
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

        # When hidden: touching the left edge (middle 20%-80% band) brings it back
        if not _is_visible:
            outside_since = None
            if now - _hidden_at < HIDE_COOLDOWN_SEC:
                edge_since = None
                time.sleep(0.05)
                continue

            work = _get_work_area_rect(user32)
            if work:
                w_left, w_top, _w_right, w_bottom = work
                work_h = w_bottom - w_top
                band_top = w_top + int(round(work_h * EDGE_VERTICAL_TOP_RATIO))
                band_bottom = w_top + int(round(work_h * EDGE_VERTICAL_BOTTOM_RATIO))
                at_left_edge = (
                    (w_left <= pt.x <= w_left + edge_px)
                    and (band_top <= pt.y <= band_bottom)
                )
            else:
                at_left_edge = False

            if at_left_edge:
                if edge_since is None:
                    edge_since = now
                elif now - edge_since >= EDGE_HOVER_DELAY_SEC:
                    edge_since = None
                    show_sidebar(by_hover=True)
            else:
                edge_since = None

            time.sleep(0.03)
            continue

        # When visible: leaving sidebar bounds for AUTO_HIDE_DELAY_SEC hides it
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
        elif is_focused and _sidebar_interacted:
            # Pause auto-hide while the user is actively focused/typing inside
            outside_since = None
        else:
            can_auto_hide = _cursor_entered or (
                (now - _shown_at >= OPEN_GRACE_SEC) and not is_focused
            )
            if can_auto_hide:
                if outside_since is None:
                    outside_since = now
                elif now - outside_since >= AUTO_HIDE_DELAY_SEC:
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

    reg_toggle = bool(user32.RegisterHotKey(None, HOTKEY_ID, MOD_ALT | MOD_NOREPEAT, VK_SPACE))
    reg_pin = bool(user32.RegisterHotKey(None, HOTKEY_PIN_ID, MOD_ALT | MOD_NOREPEAT, VK_P))

    if not reg_toggle:
        try:
            import keyboard

            keyboard.add_hotkey("alt+space", _on_hotkey, suppress=False)
            if not reg_pin:
                keyboard.add_hotkey("alt+p", _on_pin_hotkey, suppress=False)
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
    finally:
        user32.UnregisterHotKey(None, HOTKEY_ID)
        if reg_pin:
            user32.UnregisterHotKey(None, HOTKEY_PIN_ID)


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


def main():
    global _window, _tray_icon

    _enable_dpi_awareness()
    STORAGE_PATH.mkdir(parents=True, exist_ok=True)

    x, y, w, h = get_sidebar_geometry()

    menu = pystray.Menu(
        pystray.MenuItem(
            "Toggle Sidebar (Alt + Space)",
            lambda _icon, _item: toggle_sidebar(),
            default=True,
        ),
        pystray.MenuItem(
            "Auto-Show / Hide at Left Edge",
            lambda _icon, _item: toggle_auto_hide(),
            checked=lambda _item: _auto_hide_enabled,
        ),
        pystray.MenuItem("New AI Mode Chat", lambda _icon, _item: goto_home()),
        pystray.MenuItem("Snap to Left Edge", lambda _icon, _item: snap_left()),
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
