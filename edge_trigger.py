"""
Isolated Win32 Edge-Hover Auto-Show & Auto-Hide Engine.

Kept intentionally independent from pywebview, WebView2, and UI/Settings code
so UI changes cannot break screen-edge triggering or auto-hide behavior.
"""

import ctypes
import platform
import threading
import time

if platform.system() == "Windows":
    from ctypes import wintypes

EDGE_VERTICAL_TOP_RATIO = 0.20
EDGE_VERTICAL_BOTTOM_RATIO = 0.80
OPEN_GRACE_SEC = 1.2
HIDE_COOLDOWN_SEC = 0.45
POST_TOGGLE_SYNC_GRACE_SEC = 0.20


def get_work_area_rect(user32):
    """Return physical (left, top, right, bottom) of the primary work area."""
    rect = wintypes.RECT()
    SPI_GETWORKAREA = 0x0030
    if user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        return rect.left, rect.top, rect.right, rect.bottom
    return None


def is_cursor_in_edge_zone(
    px,
    py,
    work_rect,
    dock_side="left",
    edge_zone="middle",
    edge_px=6,
    top_ratio=EDGE_VERTICAL_TOP_RATIO,
    bottom_ratio=EDGE_VERTICAL_BOTTOM_RATIO,
):
    """Return True if physical cursor (px, py) is inside the configured edge strip."""
    if not work_rect:
        return False

    w_left, w_top, w_right, w_bottom = work_rect
    work_h = w_bottom - w_top

    if edge_zone == "full":
        band_top = w_top
        band_bottom = w_bottom + 120
    else:
        band_top = w_top + int(round(work_h * top_ratio))
        band_bottom = w_top + int(round(work_h * bottom_ratio))

    if not (band_top <= py <= band_bottom):
        return False

    if dock_side == "right":
        return (w_right - edge_px) <= px <= w_right
    return w_left <= px <= (w_left + edge_px)


class EdgeTriggerMonitor:
    """Self-contained daemon monitor for edge-hover show and leave auto-hide."""

    def __init__(
        self,
        get_hwnd,
        get_dpi_scale,
        get_config,
        is_paused,
        is_quitting,
        on_show,
        on_hide,
    ):
        self._get_hwnd = get_hwnd
        self._get_dpi_scale = get_dpi_scale
        self._get_config = get_config
        self._is_paused = is_paused
        self._is_quitting = is_quitting
        self._on_show = on_show
        self._on_hide = on_hide

        self._lock = threading.Lock()
        self._visible = True
        self._cursor_entered = False
        self._interacted = False
        self._shown_at = time.monotonic()
        self._hidden_at = 0.0
        self._last_action_at = 0.0
        self._thread = None

    def set_initial_visible(self, visible):
        with self._lock:
            self._visible = bool(visible)
            now = time.monotonic()
            if self._visible:
                self._shown_at = now
            else:
                self._hidden_at = now

    def notify_shown(self, interacted=True):
        with self._lock:
            self._visible = True
            self._cursor_entered = False
            self._interacted = bool(interacted)
            now = time.monotonic()
            self._shown_at = now
            self._last_action_at = now

    def notify_hidden(self):
        with self._lock:
            self._visible = False
            self._interacted = False
            now = time.monotonic()
            self._hidden_at = now
            self._last_action_at = now

    def notify_interacted(self):
        with self._lock:
            self._interacted = True

    def is_visible(self):
        with self._lock:
            return self._visible

    def start(self):
        if platform.system() != "Windows":
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        user32 = ctypes.windll.user32
        pt = wintypes.POINT()
        rect = wintypes.RECT()
        outside_since = None
        edge_since = None

        while not self._is_quitting():
            cfg = self._get_config()
            if not cfg.get("auto_hide_enabled", True) or self._is_paused():
                outside_since = None
                edge_since = None
                time.sleep(0.12)
                continue

            try:
                if not user32.GetCursorPos(ctypes.byref(pt)):
                    time.sleep(0.10)
                    continue
            except Exception:
                time.sleep(0.10)
                continue

            now = time.monotonic()
            hwnd = self._get_hwnd()

            with self._lock:
                if hwnd and (now - self._last_action_at >= POST_TOGGLE_SYNC_GRACE_SEC):
                    actually_visible = bool(user32.IsWindowVisible(hwnd))
                    if actually_visible != self._visible:
                        self._visible = actually_visible
                visible = self._visible
                hidden_at = self._hidden_at
                shown_at = self._shown_at
                cursor_entered = self._cursor_entered
                interacted = self._interacted

            scale = self._get_dpi_scale()
            base_edge_px = max(6, int(round(cfg.get("edge_trigger_px", 5) * scale)))
            hover_delay = max(0.02, cfg.get("hover_open_delay_ms", 60) / 1000.0)
            leave_delay = max(0.10, cfg.get("leave_hide_delay_ms", 400) / 1000.0)
            dock_side = cfg.get("dock_side", "left")
            edge_zone = cfg.get("edge_zone", "middle")
            pause_focused = bool(cfg.get("pause_while_focused", True))

            # Hidden -> check if cursor is touching the configured edge
            if not visible:
                outside_since = None
                if now - hidden_at < HIDE_COOLDOWN_SEC:
                    edge_since = None
                    time.sleep(0.04)
                    continue

                work = get_work_area_rect(user32)
                # Use hysteresis (+6px) once dwelling so micro-jitter never cancels open
                active_px = (base_edge_px + 6) if edge_since is not None else base_edge_px
                at_edge = is_cursor_in_edge_zone(
                    pt.x,
                    pt.y,
                    work,
                    dock_side=dock_side,
                    edge_zone=edge_zone,
                    edge_px=active_px,
                )

                if at_edge:
                    if edge_since is None:
                        edge_since = now
                    if now - edge_since >= hover_delay:
                        edge_since = None
                        self._on_show()
                else:
                    edge_since = None

                time.sleep(0.025)
                continue

            # Visible -> check if cursor left sidebar bounds
            edge_since = None
            if not hwnd:
                time.sleep(0.10)
                continue

            try:
                got_rect = user32.GetWindowRect(hwnd, ctypes.byref(rect))
            except Exception:
                time.sleep(0.10)
                continue

            if not got_rect or (rect.right - rect.left) <= 0:
                time.sleep(0.10)
                continue

            inside = (rect.left <= pt.x <= rect.right) and (rect.top <= pt.y <= rect.bottom)
            is_focused = user32.GetForegroundWindow() == hwnd

            if inside:
                with self._lock:
                    self._cursor_entered = True
                outside_since = None
            elif pause_focused and is_focused and interacted:
                outside_since = None
            else:
                can_auto_hide = cursor_entered or (
                    (now - shown_at >= OPEN_GRACE_SEC) and not is_focused
                )
                if can_auto_hide:
                    if outside_since is None:
                        outside_since = now
                    elif now - outside_since >= leave_delay:
                        outside_since = None
                        self._on_hide()
                else:
                    outside_since = None

            time.sleep(0.06)
