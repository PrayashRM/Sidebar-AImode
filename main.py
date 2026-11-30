#!/usr/bin/env python3
"""
Google AI Sidebar - System-wide desktop sidebar for Windows
Docks to the right edge of the primary monitor and loads google.com
"""

import os
import sys
import threading
import ctypes
import platform
import json
from pathlib import Path

import pywebview
import pystrich
from PIL import Image, ImageDraw
from screeninfo import get_monitors

# Windows-specific imports
if platform.system() == "Windows":
    import keyboard
    from ctypes import wintypes

# Constants
APP_TITLE = "Google AI Mode"
GOOGLE_URL = "https://google.com"
STORAGE_PATH = Path.home() / ".google_ai_sidebar"
SIDEBAR_WIDTH = 320
TITLE_BAR_HEIGHT = 32
HOTKEY = "alt+space"

# Global state
_window = None
_is_visible = True
_is_pinned = True
_tray_icon = None
_hotkey_thread = None


def get_taskbar_height():
    """
    Calculate the Windows taskbar height to avoid overlap.
    Uses Windows API to get the working area.
    """
    if platform.system() != "Windows":
        return 0

    try:
        user32 = ctypes.windll.user32
        monitor = user32.MonitorFromWindow(0, 2)  # MONITOR_DEFAULTTONEAREST = 2
        monitor_info = wintypes.MONITORINFOEX()
        monitor_info.cbSize = ctypes.sizeof(wintypes.MONITORINFOEX)
        user32.GetMonitorInfoW(monitor, ctypes.byref(monitor_info))

        primary_monitors = get_monitors()
        if primary_monitors:
            primary = primary_monitors[0]
            full_height = primary.height
            work_area = monitor_info.rcWork
            work_area_height = abs(work_area.bottom - work_area.top)
            taskbar_height = full_height - work_area_height
            return max(0, taskbar_height)
    except Exception:
        pass

    return 0


def get_sidebar_position():
    """
    Calculate the sidebar position on the primary monitor,
    accounting for taskbar height.
    """
    monitors = get_monitors()
    if not monitors:
        return 0, 0, SIDEBAR_WIDTH, 600

    primary = monitors[0]
    taskbar_height = get_taskbar_height()

    # Calculate sidebar height (full screen height minus taskbar)
    sidebar_height = primary.height - taskbar_height

    # Position at right edge, top aligned
    x = primary.x + primary.width - SIDEBAR_WIDTH
    y = primary.y

    return x, y, SIDEBAR_WIDTH, sidebar_height


def create_tray_icon():
    """
    Create a minimal 16x16 tray icon using Pillow.
    """
    img = Image.new('RGB', (16, 16), color=(60, 60, 60))
    draw = ImageDraw.Draw(img)
    
    # Draw a simple "G" pattern
    draw.rectangle((4, 2, 6, 14), fill=(100, 150, 255))
    draw.ellipse((8, 4, 12, 10), fill=(100, 150, 255))
    
    icon_path = STORAGE_PATH / "icon.png"
    img.save(icon_path)
    return str(icon_path)


def toggle_sidebar():
    """
    Toggle the sidebar visibility.
    """
    global _is_visible, _window
    
    if _window and hasattr(_window, 'hide'):
        if _is_visible:
            _window.hide()
            _is_visible = False
        else:
            _window.show()
            _window.raise_window()
            _is_visible = True


def reload_page():
    """
    Reload the current page.
    """
    global _window
    if _window and hasattr(_window, 'reload'):
        _window.reload()


def quit_app():
    """
    Quit the application cleanly.
    """
    global _window, _tray_icon
    if _window:
        _window.destroy()
    if _tray_icon:
        _tray_icon.shutdown()
    sys.exit(0)


def hide_sidebar_py():
    """
    Hide sidebar function called from JS.
    """
    toggle_sidebar()


def toggle_pin_py():
    """
    Toggle pin function called from JS.
    """
    global _is_pinned, _window
    
    if _window and hasattr(_window, 'attributes'):
        _is_pinned = not _is_pinned
        if _is_pinned:
            _window.attributes['on_top'] = True
        else:
            _window.attributes['on_top'] = False
        return _is_pinned
    return False


def goto_home():
    """
    Navigate back to the home URL.
    """
    global _window
    if _window and hasattr(_window, 'load_url'):
        _window.load_url(GOOGLE_URL)


def hotkey_listener():
    """
    Background thread for listening to global hotkey.
    """
    try:
        keyboard.add_hotkey(HOTKEY, toggle_sidebar)
        keyboard.wait()
    except Exception as e:
        print(f"Hotkey listener error: {e}")


def on_loaded():
    """
    Callback when webview is loaded - inject UI elements.
    """
    inject_ui_elements()


def inject_ui_elements():
    """
    Inject a custom UI overlay on top of the webview.
    """
    global _window
    
    if not _window:
        return
    
    # JS to inject custom header
    js = """
    (function() {
        var style = document.createElement('style');
        style.innerHTML = `
            body {
                margin: 32px 0 0 0 !important;
                padding: 0 !important;
                background: #1e1e1e !important;
                overflow-y: auto !important;
            }
            .sidebar-header {
                position: fixed;
                top: 0;
                left: 0;
                width: 100%;
                height: 32px;
                background: #2d2d2d;
                display: flex;
                align-items: center;
                justify-content: space-between;
                padding: 0 8px;
                z-index: 99999;
                user-select: none;
                font-family: Segoe UI, Arial, sans-serif;
                font-size: 12px;
                color: #e0e0e0;
            }
            .sidebar-title {
                font-weight: 500;
                color: #ffffff;
            }
            .sidebar-controls {
                display: flex;
                gap: 4px;
            }
            .sidebar-btn {
                width: 16px;
                height: 16px;
                background: #3c3c3c;
                border-radius: 2px;
                display: flex;
                align-items: center;
                justify-content: center;
                cursor: pointer;
                transition: background 0.15s;
            }
            .sidebar-btn:hover {
                background: #5c5c5c;
            }
            .sidebar-btn-icon {
                font-size: 10px;
                color: #e0e0e0;
            }
        `;
        if (!document.head.querySelector('#sidebar-style')) {
            style.id = 'sidebar-style';
            document.head.appendChild(style);
        }
        
        if (!document.body.querySelector('.sidebar-header')) {
            var header = document.createElement('div');
            header.className = 'sidebar-header';
            header.innerHTML = `<div style="display:flex;align-items:center;gap:8px;">
                    <span class="sidebar-title">Google AI Mode</span>
                </div>
                <div class="sidebar-controls">
                    <div class="sidebar-btn" id="reload-btn" title="Reload/Home">
                        <span class="sidebar-btn-icon">\\u21f3</span>
                    </div>
                    <div class="sidebar-btn" id="pin-btn" title="Pin">
                        <span class="sidebar-btn-icon">\\ud83d\\udcc9</span>
                    </div>
                    <div class="sidebar-btn" id="hide-btn" title="Hide">
                        <span class="sidebar-btn-icon">&mdash;</span>
                    </div>
                </div>`;
            document.body.insertBefore(header, document.body.firstChild);
            
            // Add button handlers
            header.querySelector('#reload-btn').onclick = function() {
                location.reload();
            };
            header.querySelector('#hide-btn').onclick = function() {
                pywebview.api.call('hide_sidebar_py', []);
            };
            header.querySelector('#pin-btn').onclick = function() {
                var pinned = pywebview.api.call('toggle_pin_py', []);
                this.querySelector('.sidebar-btn-icon').textContent = pinned ? '\\ud83d\\udcc9' : '\\ud83d\\udcc0';
            };
            
            // Header drag functionality
            header.onmousedown = function(e) {
                if (e.target !== this && !this.contains(e.target)) return;
                e.preventDefault();
                
                var startX = e.clientX;
                var startY = e.clientY;
                var rect = window.outerRect;
                
                function onMouseMove(e2) {
                    if (!rect) return;
                    var newX = rect.left + (e2.clientX - startX);
                    var newY = rect.top + (e2.clientY - startY);
                    window.moveBy(newX - rect.left, newY - rect.top);
                }
                
                function onMouseUp() {
                    document.removeEventListener('mousemove', onMouseMove);
                    document.removeEventListener('mouseup', onMouseUp);
                }
                
                document.addEventListener('mousemove', onMouseMove);
                document.addEventListener('mouseup', onMouseUp);
            };
        }
    })();
    """
    
    if _window and hasattr(_window, 'execute_javascript'):
        _window.execute_javascript(js)


def setup_webview_options():
    """
    Configure WebView2 with persistent storage and custom user agent.
    """
    STORAGE_PATH.mkdir(parents=True, exist_ok=True)
    
    webview_options = {
        "storage_path": str(STORAGE_PATH / "webdata"),
        "private_mode": False,
        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    }
    return webview_options


def create_sidebar_menu():
    """
    Create the tray icon menu items.
    """
    menu_items = [
        ("Toggle Sidebar (Alt+Space)", toggle_sidebar),
        ("Reload Google", reload_page),
        ("---", None),
        ("Quit", quit_app),
    ]
    return menu_items


def main():
    """
    Main entry point for the sidebar application.
    """
    global _window, _tray_icon, _hotkey_thread
    
    # Ensure storage directory exists
    STORAGE_PATH.mkdir(parents=True, exist_ok=True)
    
    # Setup webview options
    setup_webview_options()
    
    # Get sidebar position
    x, y, w, h = get_sidebar_position()
    
    # Create system tray icon first
    icon_path = create_tray_icon()
    
    tray_menu = pystrich.Menu(create_sidebar_menu())
    _tray_icon = pystrich.SysTrayIcon(
        icon_path,
        APP_TITLE,
        menu=tray_menu
    )
    
    # Create sidebar window with frameless, on-top style
    _window = pywebview.create_window(
        GOOGLE_URL,
        title=APP_TITLE,
        width=SIDEBAR_WIDTH,
        height=h,
        x=x,
        y=y,
        frameless=True,
        on_top=True,
        resizable=False
    )
    
    # Set up event handlers
    _window.events.loaded += on_loaded
    
    # Run tray icon in a separate thread
    tray_thread = threading.Thread(target=_tray_icon.run, daemon=True)
    tray_thread.start()
    
    # Start hotkey listener in background thread
    _hotkey_thread = threading.Thread(target=hotkey_listener, daemon=True)
    _hotkey_thread.start()
    
    # Start the webview event loop with API functions
    try:
        pywebview.start(
            functions={
                'hide_sidebar_py': hide_sidebar_py,
                'toggle_pin_py': toggle_pin_py,
                'goto_home': goto_home,
            },
            debug=False
        )
    except KeyboardInterrupt:
        pass
    finally:
        if _tray_icon:
            _tray_icon.shutdown()


if __name__ == "__main__":
    main()