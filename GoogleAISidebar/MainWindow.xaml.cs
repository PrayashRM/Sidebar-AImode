using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using Microsoft.Web.WebView2.Core;
using Brush = System.Windows.Media.Brush;
using Brushes = System.Windows.Media.Brushes;
using Color = System.Windows.Media.Color;

namespace GoogleAISidebar;

public partial class MainWindow : Window
{
    private const string UserAgent =
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) " +
        "AppleWebKit/537.36 (KHTML, like Gecko) " +
        "Chrome/131.0.0.0 Safari/537.36";

    private readonly EdgeTriggerService _edgeTrigger;
    private HwndSource? _hwndSource;
    private IntPtr _hwnd = IntPtr.Zero;
    private bool _isResizing;
    private bool _isAnimating;
    private bool _isClosing;
    private bool _allowClose;
    private string _pendingDockSide = "left";
    private string? _lastKnownUrl;

    public event Action? SettingsChanged;
    public event Action<string>? HotkeyConflictDetected;

    public MainWindow()
    {
        InitializeComponent();

        _edgeTrigger = new EdgeTriggerService(
            getHwnd: () => _hwnd,
            getSettings: () => SettingsManager.Current,
            isPaused: () => _isResizing || SettingsDrawer.Visibility == Visibility.Visible || _isAnimating,
            onShow: () => ShowSidebar(byHover: true),
            onHide: HideSidebar
        );

        Loaded += MainWindow_Loaded;
        Closing += MainWindow_Closing;
        WebView.GotFocus += (_, _) => _edgeTrigger.NotifyInteracted();
        PreviewMouseDown += (_, _) => _edgeTrigger.NotifyInteracted();
        PreviewKeyDown += (_, args) =>
        {
            _edgeTrigger.NotifyInteracted();
            if (_isResizing && (args.Key == System.Windows.Input.Key.Escape || args.Key == System.Windows.Input.Key.Enter))
            {
                ExitResizeMode();
                args.Handled = true;
            }
            else if (SettingsDrawer.Visibility == Visibility.Visible && args.Key == System.Windows.Input.Key.Escape)
            {
                CloseSettings();
                args.Handled = true;
            }
        };
    }

    private async void MainWindow_Loaded(object sender, RoutedEventArgs e)
    {
        _hwnd = new WindowInteropHelper(this).Handle;
        Win32Helper.ApplyToolWindowAndDarkStyle(this);

        _hwndSource = HwndSource.FromHwnd(_hwnd);
        _hwndSource?.AddHook(WndProc);
        RegisterConfiguredHotkeys();

        ApplyDockedBounds();
        UpdatePinVisual();
        SyncResizeHandleSide();

        if (SettingsManager.Current.StartMinimized)
        {
            Hide();
            _edgeTrigger.SetInitialVisible(false);
        }
        else
        {
            _edgeTrigger.SetInitialVisible(true);
        }

        _edgeTrigger.Start();
        await InitializeWebViewAsync();
    }

    private async Task InitializeWebViewAsync()
    {
        try
        {
            var env = await CoreWebView2Environment.CreateAsync(
                browserExecutableFolder: null,
                userDataFolder: SettingsManager.WebViewDataDirectory
            );
            await WebView.EnsureCoreWebView2Async(env);

            var core = WebView.CoreWebView2;
            core.Profile.PreferredColorScheme = CoreWebView2PreferredColorScheme.Dark;
            core.Settings.UserAgent = UserAgent;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = true;

            core.NewWindowRequested += (_, args) =>
            {
                if (!string.IsNullOrWhiteSpace(args.Uri))
                {
                    args.Handled = true;
                    try
                    {
                        Process.Start(new ProcessStartInfo(args.Uri) { UseShellExecute = true });
                    }
                    catch
                    {
                        // Ignore invalid URI launches
                    }
                }
            };

            core.NavigationCompleted += (_, _) =>
            {
                if (_isClosing) return;
                try
                {
                    _lastKnownUrl = core.Source;
                    SettingsManager.SaveLastUrl(_lastKnownUrl);
                }
                catch { }
            };

            core.SourceChanged += (_, _) =>
            {
                if (_isClosing) return;
                try
                {
                    _lastKnownUrl = core.Source;
                }
                catch { }
            };

            core.ProcessFailed += (_, _) =>
            {
                Dispatcher.InvokeAsync(() =>
                {
                    try { core.Reload(); } catch { }
                });
            };

            var initialUrl = SettingsManager.LoadInitialUrl();
            core.Navigate(initialUrl);
        }
        catch (Exception ex)
        {
            System.Diagnostics.Debug.WriteLine($"WebView2 init error: {ex.Message}");
        }
    }

    private IntPtr WndProc(IntPtr hwnd, int msg, IntPtr wParam, IntPtr lParam, ref bool handled)
    {
        if (msg == Win32Helper.WM_HOTKEY)
        {
            int id = wParam.ToInt32();
            if (id == Win32Helper.HOTKEY_TOGGLE_ID)
            {
                ToggleSidebar();
                handled = true;
            }
            else if (id == Win32Helper.HOTKEY_PIN_ID)
            {
                TogglePinFromHotkey();
                handled = true;
            }
        }
        return IntPtr.Zero;
    }

    public void RegisterConfiguredHotkeys()
    {
        if (_hwnd == IntPtr.Zero)
            return;

        Win32Helper.UnregisterHotKey(_hwnd, Win32Helper.HOTKEY_TOGGLE_ID);
        Win32Helper.UnregisterHotKey(_hwnd, Win32Helper.HOTKEY_PIN_ID);

        var conflicts = new List<string>();
        if (Win32Helper.TryParseHotkey(SettingsManager.Current.ToggleHotkey, out uint modT, out uint vkT))
        {
            if (!Win32Helper.RegisterHotKey(_hwnd, Win32Helper.HOTKEY_TOGGLE_ID, modT, vkT))
                conflicts.Add(SettingsManager.Current.ToggleHotkey);
        }

        if (Win32Helper.TryParseHotkey(SettingsManager.Current.PinHotkey, out uint modP, out uint vkP))
        {
            if (!Win32Helper.RegisterHotKey(_hwnd, Win32Helper.HOTKEY_PIN_ID, modP, vkP))
                conflicts.Add(SettingsManager.Current.PinHotkey);
        }

        if (conflicts.Count > 0)
        {
            HotkeyConflictDetected?.Invoke(
                $"Shortcut '{string.Join(", ", conflicts)}' is already in use by another app. You can change it in Settings."
            );
        }
    }

    public void ToggleSidebar()
    {
        if (IsVisible && Win32Helper.IsWindowVisible(_hwnd))
            HideSidebar();
        else
            ShowSidebar(byHover: false);
    }

    public void ShowSidebar(bool byHover = false)
    {
        if (IsVisible && Win32Helper.IsWindowVisible(_hwnd))
            return;

        Win32Helper.CapturePreviousForeground(_hwnd);

        var target = Win32Helper.GetDockedBoundsDip(
            this,
            SettingsManager.Current.DockSide,
            SettingsManager.Current.SidebarWidth,
            SettingsManager.Current.SidebarTopOffset,
            SettingsManager.Current.SidebarHeight
        );

        double offscreenX = string.Equals(SettingsManager.Current.DockSide, "right", StringComparison.OrdinalIgnoreCase)
            ? target.Left + target.Width
            : target.Left - target.Width;

        Top = target.Top;
        Width = target.Width;
        Height = target.Height;
        Left = offscreenX;

        Topmost = false;
        Topmost = true;
        Show();
        Win32Helper.ApplyToolWindowAndDarkStyle(this);
        if (byHover)
        {
            Win32Helper.RaiseTopmostNoActivate(_hwnd);
        }
        else
        {
            Win32Helper.ForceToFront(_hwnd);
            Activate();
        }
        _edgeTrigger.NotifyShown(interacted: !byHover);

        _isAnimating = true;
        var anim = new DoubleAnimation(offscreenX, target.Left, TimeSpan.FromMilliseconds(120))
        {
            EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut },
        };
        anim.Completed += async (_, _) =>
        {
            _isAnimating = false;
            Left = target.Left;
            Topmost = true;
            if (byHover)
            {
                Win32Helper.RaiseTopmostNoActivate(_hwnd);
            }
            else
            {
                Win32Helper.ForceToFront(_hwnd);
                await FocusPromptInputAsync();
            }
        };
        BeginAnimation(LeftProperty, anim);
    }

    public void HideSidebar()
    {
        if (_isClosing || !IsVisible)
            return;

        SettingsManager.SaveLastUrl(_lastKnownUrl);
        _edgeTrigger.NotifyHidden();

        double startX = Left;
        double offscreenX = string.Equals(SettingsManager.Current.DockSide, "right", StringComparison.OrdinalIgnoreCase)
            ? startX + Width
            : startX - Width;

        _isAnimating = true;
        var anim = new DoubleAnimation(startX, offscreenX, TimeSpan.FromMilliseconds(120))
        {
            EasingFunction = new CubicEase { EasingMode = EasingMode.EaseIn },
        };
        anim.Completed += (_, _) =>
        {
            _isAnimating = false;
            BeginAnimation(LeftProperty, null);
            Hide();
            Win32Helper.RestorePreviousForeground(_hwnd);
        };
        BeginAnimation(LeftProperty, anim);
    }

    private async Task FocusPromptInputAsync()
    {
        try
        {
            if (WebView.CoreWebView2 is null)
                return;
            WebView.Focus();
            await WebView.CoreWebView2.ExecuteScriptAsync(
                "document.querySelector('textarea, input[type=\"text\"], input:not([type]), [contenteditable=\"true\"]')?.focus();"
            );
        }
        catch
        {
            // Non-fatal if page is still loading
        }
    }

    public void NavigateHome()
    {
        try
        {
            WebView.CoreWebView2?.Navigate(SettingsManager.Current.HomeUrl);
        }
        catch
        {
            // Ignore
        }
    }

    public void ToggleAutoHide()
    {
        var updated = SettingsManager.Current.Clone();
        updated.AutoHideEnabled = !updated.AutoHideEnabled;
        SettingsManager.Save(updated);
        UpdatePinVisual();
        SettingsChanged?.Invoke();
    }

    private void TogglePinFromHotkey()
    {
        bool wasVisible = IsVisible && Win32Helper.IsWindowVisible(_hwnd);
        var updated = SettingsManager.Current.Clone();
        updated.AutoHideEnabled = wasVisible ? !updated.AutoHideEnabled : false;
        SettingsManager.Save(updated);
        UpdatePinVisual();
        SettingsChanged?.Invoke();

        if (!wasVisible)
            ShowSidebar(byHover: false);
    }

    public void OpenSettings()
    {
        if (!IsVisible)
            ShowSidebar(byHover: false);
        PopulateSettingsForm(SettingsManager.Current);
        WebView.Visibility = Visibility.Hidden;
        SettingsDrawer.Visibility = Visibility.Visible;
    }

    private void CloseSettings()
    {
        SettingsDrawer.Visibility = Visibility.Collapsed;
        if (!_isResizing)
            WebView.Visibility = Visibility.Visible;
    }

    public void ApplyDockedBounds()
    {
        var bounds = Win32Helper.GetDockedBoundsDip(
            this,
            SettingsManager.Current.DockSide,
            SettingsManager.Current.SidebarWidth,
            SettingsManager.Current.SidebarTopOffset,
            SettingsManager.Current.SidebarHeight
        );
        BeginAnimation(LeftProperty, null);
        Left = bounds.Left;
        Top = bounds.Top;
        Width = bounds.Width;
        Height = bounds.Height;
    }

    private void SyncResizeHandleSide()
    {
        SideResizeThumb.HorizontalAlignment = string.Equals(SettingsManager.Current.DockSide, "right", StringComparison.OrdinalIgnoreCase)
            ? System.Windows.HorizontalAlignment.Left
            : System.Windows.HorizontalAlignment.Right;
    }

    private void UpdatePinVisual()
    {
        bool keepOpen = !SettingsManager.Current.AutoHideEnabled;
        PinButtonText.Text = keepOpen ? "📌 Pinned" : "📍 Auto";
        PinButtonText.Foreground = keepOpen
            ? new SolidColorBrush(Color.FromRgb(138, 180, 248))
            : new SolidColorBrush(Color.FromRgb(189, 193, 198));
        PinButton.Background = keepOpen
            ? new SolidColorBrush(Color.FromArgb(40, 138, 180, 248))
            : new SolidColorBrush(Color.FromRgb(45, 46, 48));
        PinButton.BorderBrush = keepOpen
            ? new SolidColorBrush(Color.FromRgb(138, 180, 248))
            : new SolidColorBrush(Color.FromRgb(60, 64, 67));
        PinButton.ToolTip = keepOpen
            ? "Pinned open (Click or Alt+P to Auto-Hide)"
            : "Auto-hide on mouse leave (Click or Alt+P to Keep Open)";
    }

    private void PopulateSettingsForm(SidebarSettings cfg)
    {
        _pendingDockSide = cfg.DockSide;
        UpdateDockButtons();
        AutoHideCheck.IsChecked = cfg.AutoHideEnabled;
        EdgeZoneCombo.SelectedIndex = cfg.EdgeZone == "full" ? 1 : 0;
        EdgePxSlider.Value = cfg.EdgeTriggerPx;
        EdgePxLabel.Text = $"{cfg.EdgeTriggerPx}px";
        HoverDelaySlider.Value = cfg.HoverOpenDelayMs;
        HoverDelayLabel.Text = $"{cfg.HoverOpenDelayMs}ms";
        LeaveDelaySlider.Value = cfg.LeaveHideDelayMs;
        LeaveDelayLabel.Text = $"{cfg.LeaveHideDelayMs}ms";
        PauseFocusedCheck.IsChecked = cfg.PauseWhileFocused;
        ToggleHotkeyBox.Text = cfg.ToggleHotkey;
        PinHotkeyBox.Text = cfg.PinHotkey;
        StartMinimizedCheck.IsChecked = cfg.StartMinimized;
        StartupCheck.IsChecked = cfg.LaunchOnStartup;
        ResumeChatCheck.IsChecked = cfg.ResumeLastChat;
        HomeUrlBox.Text = cfg.HomeUrl;
    }

    private void UpdateDockButtons()
    {
        bool isLeft = _pendingDockSide != "right";
        Brush activeBg = new SolidColorBrush(Color.FromRgb(138, 180, 248));
        Brush activeFg = new SolidColorBrush(Color.FromRgb(26, 27, 30));
        Brush inactiveFg = new SolidColorBrush(Color.FromRgb(189, 193, 198));

        DockLeftBtn.Background = isLeft ? activeBg : Brushes.Transparent;
        DockLeftBtn.Foreground = isLeft ? activeFg : inactiveFg;
        DockLeftBtn.FontWeight = isLeft ? FontWeights.SemiBold : FontWeights.Normal;

        DockRightBtn.Background = !isLeft ? activeBg : Brushes.Transparent;
        DockRightBtn.Foreground = !isLeft ? activeFg : inactiveFg;
        DockRightBtn.FontWeight = !isLeft ? FontWeights.SemiBold : FontWeights.Normal;
    }

    private void NewChatButton_Click(object sender, RoutedEventArgs e) => NavigateHome();
    private void PinButton_Click(object sender, RoutedEventArgs e) => ToggleAutoHide();

    private void SettingsButton_Click(object sender, RoutedEventArgs e)
    {
        if (SettingsDrawer.Visibility == Visibility.Visible)
            CloseSettings();
        else
            OpenSettings();
    }

    private void CloseSettingsButton_Click(object sender, RoutedEventArgs e) => CloseSettings();

    private void DockLeftBtn_Click(object sender, RoutedEventArgs e)
    {
        _pendingDockSide = "left";
        UpdateDockButtons();
    }

    private void DockRightBtn_Click(object sender, RoutedEventArgs e)
    {
        _pendingDockSide = "right";
        UpdateDockButtons();
    }

    private void EdgePxSlider_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (EdgePxLabel is not null)
            EdgePxLabel.Text = $"{(int)e.NewValue}px";
    }

    private void HoverDelaySlider_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (HoverDelayLabel is not null)
            HoverDelayLabel.Text = $"{(int)e.NewValue}ms";
    }

    private void LeaveDelaySlider_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (LeaveDelayLabel is not null)
            LeaveDelayLabel.Text = $"{(int)e.NewValue}ms";
    }

    private void SaveSettingsButton_Click(object sender, RoutedEventArgs e)
    {
        var updated = new SidebarSettings
        {
            DockSide = _pendingDockSide,
            SidebarWidth = SettingsManager.Current.SidebarWidth,
            SidebarTopOffset = SettingsManager.Current.SidebarTopOffset,
            SidebarHeight = SettingsManager.Current.SidebarHeight,
            AutoHideEnabled = AutoHideCheck.IsChecked ?? true,
            EdgeZone = (EdgeZoneCombo.SelectedItem as ComboBoxItem)?.Tag?.ToString() ?? "middle",
            EdgeTriggerPx = (int)EdgePxSlider.Value,
            HoverOpenDelayMs = (int)HoverDelaySlider.Value,
            LeaveHideDelayMs = (int)LeaveDelaySlider.Value,
            PauseWhileFocused = PauseFocusedCheck.IsChecked ?? true,
            ToggleHotkey = ToggleHotkeyBox.Text,
            PinHotkey = PinHotkeyBox.Text,
            StartMinimized = StartMinimizedCheck.IsChecked ?? false,
            LaunchOnStartup = StartupCheck.IsChecked ?? false,
            ResumeLastChat = ResumeChatCheck.IsChecked ?? true,
            HomeUrl = HomeUrlBox.Text,
        };

        SettingsManager.Save(updated);
        RegisterConfiguredHotkeys();
        ApplyDockedBounds();
        SyncResizeHandleSide();
        UpdatePinVisual();
        SettingsChanged?.Invoke();
        CloseSettings();
    }

    private void ResetSettingsButton_Click(object sender, RoutedEventArgs e)
    {
        var defaults = SettingsManager.Reset();
        PopulateSettingsForm(defaults);
        RegisterConfiguredHotkeys();
        ApplyDockedBounds();
        SyncResizeHandleSide();
        UpdatePinVisual();
        SettingsChanged?.Invoke();
    }

    private void ResizeSidebarButton_Click(object sender, RoutedEventArgs e) => EnterResizeMode();

    private void DoneResizingButton_Click(object sender, RoutedEventArgs e) => ExitResizeMode();

    private void EnterResizeMode()
    {
        SettingsDrawer.Visibility = Visibility.Collapsed;
        _isResizing = true;
        SyncResizeHandleSide();
        WebView.Visibility = Visibility.Hidden;
        ResizeOverlay.Visibility = Visibility.Visible;
        UpdateResizeDimensionsText();
        Focus();
    }

    private void ExitResizeMode()
    {
        PersistCurrentBounds();
        ResizeOverlay.Visibility = Visibility.Collapsed;
        WebView.Visibility = Visibility.Visible;
        _isResizing = false;
    }

    private void UpdateResizeDimensionsText()
    {
        ResizeDimensionsText.Text = $"{(int)Math.Round(Width)} × {(int)Math.Round(Height)}";
    }

    private Rect GetCurrentWorkAreaDip() => Win32Helper.GetWorkingAreaDip(this);

    private void TopResizeThumb_DragDelta(object sender, DragDeltaEventArgs e)
    {
        var wa = GetCurrentWorkAreaDip();
        double waBottom = wa.Top + wa.Height;
        double currentBottom = Top + Height;

        double newTop = Math.Clamp(Top + e.VerticalChange, wa.Top, currentBottom - 300);
        double newHeight = currentBottom - newTop;
        Top = newTop;
        Height = newHeight;
        UpdateResizeDimensionsText();
    }

    private void BottomResizeThumb_DragDelta(object sender, DragDeltaEventArgs e)
    {
        var wa = GetCurrentWorkAreaDip();
        double maxH = (wa.Top + wa.Height) - Top;
        Height = Math.Clamp(Height + e.VerticalChange, 300, maxH);
        UpdateResizeDimensionsText();
    }

    private void SideResizeThumb_DragDelta(object sender, DragDeltaEventArgs e)
    {
        var wa = GetCurrentWorkAreaDip();
        double maxW = Math.Max(320, wa.Width * 0.85);
        bool isRight = string.Equals(SettingsManager.Current.DockSide, "right", StringComparison.OrdinalIgnoreCase);

        double proposedW = isRight ? Width - e.HorizontalChange : Width + e.HorizontalChange;
        double clampedW = Math.Clamp(proposedW, 320, maxW);

        Width = clampedW;
        if (isRight)
        {
            Left = (wa.Left + wa.Width) - clampedW;
        }
        else
        {
            Left = wa.Left;
        }
        UpdateResizeDimensionsText();
    }

    private void AnyResizeThumb_DragCompleted(object sender, DragCompletedEventArgs e) => PersistCurrentBounds();

    private void PersistCurrentBounds()
    {
        var wa = GetCurrentWorkAreaDip();
        var updated = SettingsManager.Current.Clone();
        updated.SidebarWidth = (int)Math.Round(Width);
        updated.SidebarTopOffset = Math.Max(0, (int)Math.Round(Top - wa.Top));

        bool isFullHeight = Math.Abs(Height - wa.Height) <= 2 && updated.SidebarTopOffset <= 2;
        updated.SidebarHeight = isFullHeight ? 0 : (int)Math.Round(Height);
        if (isFullHeight)
            updated.SidebarTopOffset = 0;

        SettingsManager.Save(updated);
    }

    public void ForceClose()
    {
        _allowClose = true;
        Close();
    }

    private void MainWindow_Closing(object? sender, System.ComponentModel.CancelEventArgs e)
    {
        if (!_allowClose)
        {
            e.Cancel = true;
            HideSidebar();
            return;
        }

        _isClosing = true;
        SettingsManager.SaveLastUrl(_lastKnownUrl);
        _edgeTrigger.Stop();
        if (_hwnd != IntPtr.Zero)
        {
            Win32Helper.UnregisterHotKey(_hwnd, Win32Helper.HOTKEY_TOGGLE_ID);
            Win32Helper.UnregisterHotKey(_hwnd, Win32Helper.HOTKEY_PIN_ID);
        }
        _hwndSource?.RemoveHook(WndProc);
        try
        {
            WebView?.Dispose();
        }
        catch
        {
            // Ignore RCW teardown exceptions on shutdown
        }
    }
}
