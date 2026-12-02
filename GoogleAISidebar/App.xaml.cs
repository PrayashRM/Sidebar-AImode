using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows;
using System.Windows.Forms;

namespace GoogleAISidebar;

public partial class App : System.Windows.Application
{
    private const string MutexName = @"Local\GoogleAISidebar_Native_SingleInstance";
    private const string ShowEventName = @"Local\GoogleAISidebar_Native_ShowEvent";

    private Mutex? _singleInstanceMutex;
    private EventWaitHandle? _showEvent;
    private NotifyIcon? _trayIcon;
    private MainWindow? _mainWindow;
    private ToolStripMenuItem? _autoHideMenuItem;

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);

        DispatcherUnhandledException += (_, args) =>
        {
            if (args.Exception is System.Runtime.InteropServices.InvalidComObjectException)
                args.Handled = true;
        };

        _singleInstanceMutex = new Mutex(initiallyOwned: true, MutexName, out bool createdNew);
        if (!createdNew)
        {
            try
            {
                using var evt = EventWaitHandle.OpenExisting(ShowEventName);
                evt.Set();
            }
            catch
            {
                // Ignore if existing instance is still initializing
            }
            Shutdown();
            return;
        }

        _showEvent = new EventWaitHandle(initialState: false, EventResetMode.AutoReset, ShowEventName);
        ThreadPool.RegisterWaitForSingleObject(
            _showEvent,
            (_, _) => Dispatcher.InvokeAsync(() => _mainWindow?.ShowSidebar(byHover: false)),
            state: null,
            millisecondsTimeOutInterval: -1,
            executeOnlyOnce: false
        );

        ShutdownMode = ShutdownMode.OnExplicitShutdown;
        SettingsManager.Load();

        _mainWindow = new MainWindow();
        _mainWindow.SettingsChanged += () =>
        {
            if (_autoHideMenuItem is not null)
                _autoHideMenuItem.Checked = SettingsManager.Current.AutoHideEnabled;
        };
        _mainWindow.HotkeyConflictDetected += msg =>
        {
            _trayIcon?.ShowBalloonTip(3500, "Google AI Mode Sidebar", msg, ToolTipIcon.Warning);
        };

        InitializeTrayIcon();

        if (SettingsManager.Current.StartMinimized)
        {
            // Force HWND creation so WebView2 pre-warms silently in background
            var _ = new System.Windows.Interop.WindowInteropHelper(_mainWindow).EnsureHandle();
        }
        else
        {
            _mainWindow.Show();
        }
    }

    private void InitializeTrayIcon()
    {
        var menu = new ContextMenuStrip();
        menu.Items.Add("Toggle Sidebar", null, (_, _) => _mainWindow?.ToggleSidebar());

        _autoHideMenuItem = new ToolStripMenuItem("Auto-Show / Hide at Edge")
        {
            Checked = SettingsManager.Current.AutoHideEnabled,
        };
        _autoHideMenuItem.Click += (_, _) => _mainWindow?.ToggleAutoHide();
        menu.Items.Add(_autoHideMenuItem);

        menu.Items.Add("New AI Mode Chat", null, (_, _) => _mainWindow?.NavigateHome());
        menu.Items.Add("Snap to Dock Edge", null, (_, _) => _mainWindow?.ApplyDockedBounds());
        menu.Items.Add("Settings...", null, (_, _) => _mainWindow?.OpenSettings());
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("Exit", null, (_, _) => ExitApplication());

        _trayIcon = new NotifyIcon
        {
            Icon = CreateTrayIcon(),
            Text = "Google AI Mode Sidebar",
            ContextMenuStrip = menu,
            Visible = true,
        };
        _trayIcon.DoubleClick += (_, _) => _mainWindow?.ToggleSidebar();
    }

    private static Icon CreateTrayIcon()
    {
        using var bmp = new Bitmap(64, 64);
        using var g = Graphics.FromImage(bmp);
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.Clear(Color.FromArgb(30, 30, 30));
        using var bgBrush = new SolidBrush(Color.FromArgb(45, 45, 45));
        using var pen = new Pen(Color.FromArgb(100, 150, 255), 3);
        using var accent = new SolidBrush(Color.FromArgb(100, 150, 255));
        g.FillRectangle(bgBrush, 8, 8, 48, 48);
        g.DrawRectangle(pen, 8, 8, 48, 48);
        g.FillRectangle(accent, 22, 16, 8, 32);
        g.FillEllipse(accent, 34, 22, 12, 12);
        return Icon.FromHandle(bmp.GetHicon());
    }

    private void ExitApplication()
    {
        if (_trayIcon is not null)
        {
            _trayIcon.Visible = false;
            _trayIcon.Dispose();
        }
        _mainWindow?.ForceClose();
        _showEvent?.Dispose();
        _singleInstanceMutex?.Dispose();
        Shutdown();
    }
}
