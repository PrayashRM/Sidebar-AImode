using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Forms;
using System.Windows.Interop;
using System.Windows.Media;

namespace GoogleAISidebar;

public static class Win32Helper
{
    public const int WM_HOTKEY = 0x0312;
    public const int HOTKEY_TOGGLE_ID = 1;
    public const int HOTKEY_PIN_ID = 2;

    private const int GWL_EXSTYLE = -20;
    private const int WS_EX_TOOLWINDOW = 0x00000080;
    private const int WS_EX_APPWINDOW = 0x00040000;

    private const uint SWP_NOSIZE = 0x0001;
    private const uint SWP_NOMOVE = 0x0002;
    private const uint SWP_NOZORDER = 0x0004;
    private const uint SWP_NOACTIVATE = 0x0010;
    private const uint SWP_FRAMECHANGED = 0x0020;
    private const uint SWP_SHOWWINDOW = 0x0040;
    private const uint SWP_ASYNCWINDOWPOS = 0x4000;
    private const int SW_RESTORE = 9;
    private static readonly IntPtr HWND_TOPMOST = new(-1);
    private static readonly IntPtr HWND_NOTOPMOST = new(-2);

    private const int DWMWA_USE_IMMERSIVE_DARK_MODE = 20;
    private const int DWMWA_WINDOW_CORNER_PREFERENCE = 33;
    private const int DWMWCP_ROUND = 2;

    private const uint MOD_ALT = 0x0001;
    private const uint MOD_CONTROL = 0x0002;
    private const uint MOD_SHIFT = 0x0004;
    private const uint MOD_WIN = 0x0008;
    private const uint MOD_NOREPEAT = 0x4000;

    [StructLayout(LayoutKind.Sequential)]
    public struct RECT
    {
        public int Left;
        public int Top;
        public int Right;
        public int Bottom;
    }

    [DllImport("user32.dll", SetLastError = true)]
    private static extern int GetWindowLong(IntPtr hWnd, int nIndex);

    [DllImport("user32.dll", SetLastError = true)]
    private static extern int SetWindowLong(IntPtr hWnd, int nIndex, int dwNewLong);

    [DllImport("user32.dll", SetLastError = true)]
    private static extern bool SetWindowPos(
        IntPtr hWnd,
        IntPtr hWndInsertAfter,
        int x,
        int y,
        int cx,
        int cy,
        uint uFlags
    );

    [DllImport("user32.dll", SetLastError = true)]
    public static extern bool RegisterHotKey(IntPtr hWnd, int id, uint fsModifiers, uint vk);

    [DllImport("user32.dll", SetLastError = true)]
    public static extern bool UnregisterHotKey(IntPtr hWnd, int id);

    [DllImport("user32.dll")]
    public static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern bool BringWindowToTop(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);

    [DllImport("kernel32.dll")]
    private static extern uint GetCurrentThreadId();

    [DllImport("user32.dll")]
    private static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);

    [DllImport("user32.dll")]
    public static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);

    [DllImport("user32.dll")]
    public static extern bool IsWindowVisible(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

    private static IntPtr _previousForegroundHwnd = IntPtr.Zero;

    public static void ApplyToolWindowAndDarkStyle(Window window)
    {
        var hwnd = new WindowInteropHelper(window).Handle;
        if (hwnd == IntPtr.Zero)
            return;

        int exStyle = GetWindowLong(hwnd, GWL_EXSTYLE);
        int newStyle = (exStyle | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW;
        if (newStyle != exStyle)
        {
            SetWindowLong(hwnd, GWL_EXSTYLE, newStyle);
            SetWindowPos(hwnd, IntPtr.Zero, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED);
        }

        try
        {
            int dark = 1;
            DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ref dark, sizeof(int));
            int corner = DWMWCP_ROUND;
            DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ref corner, sizeof(int));
        }
        catch
        {
            // Older Windows 10 builds may not support DWMWA_WINDOW_CORNER_PREFERENCE
        }
    }

    public static void CapturePreviousForeground(IntPtr sidebarHwnd)
    {
        var fg = GetForegroundWindow();
        if (fg != IntPtr.Zero && fg != sidebarHwnd)
            _previousForegroundHwnd = fg;
    }

    public static void RaiseTopmostNoActivate(IntPtr sidebarHandle)
    {
        if (sidebarHandle == IntPtr.Zero)
            return;
        ShowWindow(sidebarHandle, SW_RESTORE);
        SetWindowPos(sidebarHandle, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW);
        SetWindowPos(sidebarHandle, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW);
    }

    public static void ForceToFront(IntPtr sidebarHandle)
    {
        if (sidebarHandle == IntPtr.Zero)
            return;

        IntPtr foregroundHwnd = GetForegroundWindow();
        uint currentThreadId = GetCurrentThreadId();
        uint foregroundThreadId = foregroundHwnd != IntPtr.Zero
            ? GetWindowThreadProcessId(foregroundHwnd, out _)
            : 0;

        bool attached = false;
        if (foregroundHwnd != IntPtr.Zero && foregroundThreadId != 0 && foregroundThreadId != currentThreadId)
        {
            attached = AttachThreadInput(currentThreadId, foregroundThreadId, true);
        }

        try
        {
            ShowWindow(sidebarHandle, SW_RESTORE);
            SetWindowPos(sidebarHandle, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW);
            SetWindowPos(sidebarHandle, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW);
            BringWindowToTop(sidebarHandle);
            SetForegroundWindow(sidebarHandle);
        }
        finally
        {
            if (attached)
            {
                AttachThreadInput(currentThreadId, foregroundThreadId, false);
            }
        }
    }

    public static void RestorePreviousForeground(IntPtr sidebarHwnd)
    {
        var prev = _previousForegroundHwnd;
        _previousForegroundHwnd = IntPtr.Zero;
        if (prev != IntPtr.Zero && prev != sidebarHwnd && IsWindowVisible(prev))
        {
            SetForegroundWindow(prev);
        }
    }

    public static void RaiseTopmostAsync(IntPtr hwnd)
    {
        if (hwnd == IntPtr.Zero)
            return;
        SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS);
    }

    public static Rect GetWorkingAreaDip(Window window, Screen? targetScreen = null)
    {
        var screen = targetScreen ?? Screen.FromPoint(System.Windows.Forms.Cursor.Position);
        var wa = screen.WorkingArea;

        double scaleX = 1.0;
        double scaleY = 1.0;
        var source = PresentationSource.FromVisual(window);
        if (source?.CompositionTarget is not null)
        {
            Matrix m = source.CompositionTarget.TransformFromDevice;
            scaleX = 1.0 / m.M11;
            scaleY = 1.0 / m.M22;
        }

        return new Rect(wa.Left / scaleX, wa.Top / scaleY, wa.Width / scaleX, wa.Height / scaleY);
    }

    public static Rect GetDockedBoundsDip(
        Window window,
        string dockSide,
        int logicalWidth,
        int topOffset = 0,
        int logicalHeight = 0,
        Screen? targetScreen = null)
    {
        var wa = GetWorkingAreaDip(window, targetScreen);

        double maxW = Math.Max(320, wa.Width * 0.85);
        double clampedW = Math.Clamp(logicalWidth, 320, maxW);
        double x = string.Equals(dockSide, "right", StringComparison.OrdinalIgnoreCase)
            ? wa.Left + wa.Width - clampedW
            : wa.Left;

        double clampedTopOffset = Math.Clamp(topOffset, 0, Math.Max(0, wa.Height - 300));
        double maxH = wa.Height - clampedTopOffset;
        double clampedH = logicalHeight <= 0 ? maxH : Math.Clamp(logicalHeight, 300, maxH);

        return new Rect(x, wa.Top + clampedTopOffset, clampedW, clampedH);
    }

    public static bool TryParseHotkey(string spec, out uint modifiers, out uint vk)
    {
        modifiers = MOD_NOREPEAT;
        vk = 0;
        if (string.IsNullOrWhiteSpace(spec))
            return false;

        string? keyToken = null;
        foreach (var raw in spec.Split('+', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var part = raw.ToLowerInvariant();
            switch (part)
            {
                case "alt":
                    modifiers |= MOD_ALT;
                    break;
                case "ctrl":
                case "control":
                    modifiers |= MOD_CONTROL;
                    break;
                case "shift":
                    modifiers |= MOD_SHIFT;
                    break;
                case "win":
                    modifiers |= MOD_WIN;
                    break;
                default:
                    if (keyToken is not null)
                        return false;
                    keyToken = part;
                    break;
            }
        }

        if (keyToken is null || modifiers == MOD_NOREPEAT)
            return false;

        vk = keyToken switch
        {
            "space" => 0x20,
            "tab" => 0x09,
            "enter" => 0x0D,
            "esc" or "escape" => 0x1B,
            "grave" or "`" => 0xC0,
            _ => 0,
        };

        if (vk != 0)
            return true;

        if (keyToken.Length == 1)
        {
            char c = char.ToUpperInvariant(keyToken[0]);
            if ((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'))
            {
                vk = c;
                return true;
            }
        }

        if (keyToken.StartsWith('f') && int.TryParse(keyToken[1..], out int fNum) && fNum is >= 1 and <= 12)
        {
            vk = (uint)(0x70 + (fNum - 1));
            return true;
        }

        return false;
    }
}
