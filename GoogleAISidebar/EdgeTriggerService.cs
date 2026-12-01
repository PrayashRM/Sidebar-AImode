using System.Windows.Forms;
using System.Windows.Threading;

namespace GoogleAISidebar;

/// <summary>
/// Isolated edge-hover auto-show and leave auto-hide service.
/// Decoupled from WebView2 and Settings UI internals so UI edits cannot break edge triggers.
/// </summary>
public sealed class EdgeTriggerService
{
    private const double TopBandRatio = 0.20;
    private const double BottomBandRatio = 0.80;
    private const double OpenGraceSec = 1.20;
    private const double HideCooldownSec = 0.45;
    private const double PostToggleSyncGraceSec = 0.20;

    private readonly Func<IntPtr> _getHwnd;
    private readonly Func<SidebarSettings> _getSettings;
    private readonly Func<bool> _isPaused;
    private readonly Action _onShow;
    private readonly Action _onHide;

    private readonly DispatcherTimer _timer;
    private bool _visible = true;
    private bool _cursorEntered;
    private bool _interacted;
    private DateTime _shownAt = DateTime.UtcNow;
    private DateTime _hiddenAt = DateTime.MinValue;
    private DateTime _lastActionAt = DateTime.MinValue;
    private DateTime? _edgeSince;
    private DateTime? _outsideSince;

    public EdgeTriggerService(
        Func<IntPtr> getHwnd,
        Func<SidebarSettings> getSettings,
        Func<bool> isPaused,
        Action onShow,
        Action onHide)
    {
        _getHwnd = getHwnd;
        _getSettings = getSettings;
        _isPaused = isPaused;
        _onShow = onShow;
        _onHide = onHide;

        _timer = new DispatcherTimer(DispatcherPriority.Background)
        {
            Interval = TimeSpan.FromMilliseconds(30),
        };
        _timer.Tick += OnTick;
    }

    public void SetInitialVisible(bool visible)
    {
        _visible = visible;
        var now = DateTime.UtcNow;
        if (visible)
            _shownAt = now;
        else
            _hiddenAt = now;
    }

    public void NotifyShown(bool interacted)
    {
        _visible = true;
        _cursorEntered = false;
        _interacted = interacted;
        var now = DateTime.UtcNow;
        _shownAt = now;
        _lastActionAt = now;
        _edgeSince = null;
        _outsideSince = null;
    }

    public void NotifyHidden()
    {
        _visible = false;
        _interacted = false;
        var now = DateTime.UtcNow;
        _hiddenAt = now;
        _lastActionAt = now;
        _edgeSince = null;
        _outsideSince = null;
    }

    public void NotifyInteracted() => _interacted = true;

    public void Start() => _timer.Start();
    public void Stop() => _timer.Stop();

    private void OnTick(object? sender, EventArgs e)
    {
        var cfg = _getSettings();
        if (!cfg.AutoHideEnabled || _isPaused())
        {
            _edgeSince = null;
            _outsideSince = null;
            _timer.Interval = TimeSpan.FromMilliseconds(100);
            return;
        }

        var now = DateTime.UtcNow;
        var hwnd = _getHwnd();
        if (hwnd != IntPtr.Zero && (now - _lastActionAt).TotalSeconds >= PostToggleSyncGraceSec)
        {
            _visible = Win32Helper.IsWindowVisible(hwnd);
        }

        var cursor = Cursor.Position;

        if (!_visible)
        {
            _timer.Interval = TimeSpan.FromMilliseconds(25);
            _outsideSince = null;

            if ((now - _hiddenAt).TotalSeconds < HideCooldownSec)
            {
                _edgeSince = null;
                return;
            }

            var screen = Screen.FromPoint(cursor);
            var wa = screen.WorkingArea;
            int basePx = Math.Max(6, cfg.EdgeTriggerPx);
            int activePx = _edgeSince.HasValue ? basePx + 6 : basePx;

            int bandTop = string.Equals(cfg.EdgeZone, "full", StringComparison.OrdinalIgnoreCase)
                ? wa.Top
                : wa.Top + (int)Math.Round(wa.Height * TopBandRatio);
            int bandBottom = string.Equals(cfg.EdgeZone, "full", StringComparison.OrdinalIgnoreCase)
                ? wa.Bottom + 120
                : wa.Top + (int)Math.Round(wa.Height * BottomBandRatio);

            bool inVerticalBand = cursor.Y >= bandTop && cursor.Y <= bandBottom;
            bool inHorizontalEdge = string.Equals(cfg.DockSide, "right", StringComparison.OrdinalIgnoreCase)
                ? cursor.X >= wa.Right - activePx && cursor.X <= wa.Right
                : cursor.X >= wa.Left && cursor.X <= wa.Left + activePx;

            if (inVerticalBand && inHorizontalEdge)
            {
                _edgeSince ??= now;
                if ((now - _edgeSince.Value).TotalMilliseconds >= cfg.HoverOpenDelayMs)
                {
                    _edgeSince = null;
                    _onShow();
                }
            }
            else
            {
                _edgeSince = null;
            }
            return;
        }

        _timer.Interval = TimeSpan.FromMilliseconds(55);
        _edgeSince = null;

        if (hwnd == IntPtr.Zero || !Win32Helper.GetWindowRect(hwnd, out var rect) || (rect.Right - rect.Left) <= 0)
            return;

        bool inside = cursor.X >= rect.Left && cursor.X <= rect.Right && cursor.Y >= rect.Top && cursor.Y <= rect.Bottom;
        bool isFocused = Win32Helper.GetForegroundWindow() == hwnd;

        if (inside)
        {
            _cursorEntered = true;
            _outsideSince = null;
        }
        else if (cfg.PauseWhileFocused && isFocused && _interacted)
        {
            _outsideSince = null;
        }
        else
        {
            bool canAutoHide = _cursorEntered || ((now - _shownAt).TotalSeconds >= OpenGraceSec && !isFocused);
            if (canAutoHide)
            {
                _outsideSince ??= now;
                if ((now - _outsideSince.Value).TotalMilliseconds >= cfg.LeaveHideDelayMs)
                {
                    _outsideSince = null;
                    _onHide();
                }
            }
            else
            {
                _outsideSince = null;
            }
        }
    }
}
