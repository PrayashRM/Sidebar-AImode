using System.IO;
using System.Text.Json;
using Microsoft.Win32;

namespace GoogleAISidebar;

public sealed class SidebarSettings
{
    public const string DefaultHomeUrl = "https://www.google.com/search?udm=50";

    public string DockSide { get; set; } = "left";
    public int SidebarWidth { get; set; } = 420;
    public int SidebarTopOffset { get; set; } = 0;
    public int SidebarHeight { get; set; } = 0;
    public bool AutoHideEnabled { get; set; } = true;
    public string EdgeZone { get; set; } = "middle";
    public int EdgeTriggerPx { get; set; } = 5;
    public int HoverOpenDelayMs { get; set; } = 60;
    public int LeaveHideDelayMs { get; set; } = 400;
    public bool PauseWhileFocused { get; set; } = true;
    public string ToggleHotkey { get; set; } = "alt+space";
    public string PinHotkey { get; set; } = "alt+p";
    public bool StartMinimized { get; set; } = false;
    public bool LaunchOnStartup { get; set; } = false;
    public bool ResumeLastChat { get; set; } = true;
    public string HomeUrl { get; set; } = DefaultHomeUrl;

    public SidebarSettings Clone() => (SidebarSettings)MemberwiseClone();

    public void Sanitize()
    {
        DockSide = string.Equals(DockSide, "right", StringComparison.OrdinalIgnoreCase) ? "right" : "left";
        SidebarWidth = Math.Clamp(SidebarWidth, 320, 1400);
        SidebarTopOffset = Math.Max(0, SidebarTopOffset);
        SidebarHeight = SidebarHeight <= 0 ? 0 : Math.Max(300, SidebarHeight);
        EdgeZone = string.Equals(EdgeZone, "full", StringComparison.OrdinalIgnoreCase) ? "full" : "middle";
        EdgeTriggerPx = Math.Clamp(EdgeTriggerPx, 2, 12);
        HoverOpenDelayMs = Math.Clamp(HoverOpenDelayMs, 20, 300);
        LeaveHideDelayMs = Math.Clamp(LeaveHideDelayMs, 150, 1000);
        ToggleHotkey = string.IsNullOrWhiteSpace(ToggleHotkey) ? "alt+space" : ToggleHotkey.Trim().ToLowerInvariant();
        PinHotkey = string.IsNullOrWhiteSpace(PinHotkey) ? "alt+p" : PinHotkey.Trim().ToLowerInvariant();

        if (string.IsNullOrWhiteSpace(HomeUrl) ||
            (!HomeUrl.StartsWith("https://", StringComparison.OrdinalIgnoreCase) &&
             !HomeUrl.StartsWith("http://", StringComparison.OrdinalIgnoreCase)))
        {
            HomeUrl = DefaultHomeUrl;
        }
    }
}

public static class SettingsManager
{
    private const string StartupRegPath = @"Software\Microsoft\Windows\CurrentVersion\Run";
    private const string StartupRegName = "GoogleAI_Sidebar";

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
    };

    public static string DataDirectory { get; } = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "GoogleAISidebar"
    );

    public static string WebViewDataDirectory => Path.Combine(DataDirectory, "webdata");
    private static string SettingsPath => Path.Combine(DataDirectory, "settings.json");
    private static string LastUrlPath => Path.Combine(DataDirectory, "last_url.txt");

    public static SidebarSettings Current { get; private set; } = new();

    public static SidebarSettings Load()
    {
        Directory.CreateDirectory(DataDirectory);
        SidebarSettings loaded;
        try
        {
            if (File.Exists(SettingsPath))
            {
                var json = File.ReadAllText(SettingsPath);
                loaded = JsonSerializer.Deserialize<SidebarSettings>(json) ?? new SidebarSettings();
            }
            else
            {
                loaded = new SidebarSettings();
            }
        }
        catch
        {
            loaded = new SidebarSettings();
        }

        loaded.Sanitize();
        Current = loaded;
        return Current;
    }

    public static SidebarSettings Save(SidebarSettings updated)
    {
        Directory.CreateDirectory(DataDirectory);
        updated.Sanitize();
        Current = updated.Clone();

        try
        {
            File.WriteAllText(SettingsPath, JsonSerializer.Serialize(Current, JsonOptions));
        }
        catch
        {
            // Keep running even if disk write fails
        }

        SyncWindowsStartup(Current.LaunchOnStartup);
        return Current;
    }

    public static SidebarSettings Reset()
    {
        return Save(new SidebarSettings());
    }

    public static string LoadInitialUrl()
    {
        if (!Current.ResumeLastChat)
            return Current.HomeUrl;

        try
        {
            if (File.Exists(LastUrlPath))
            {
                var saved = File.ReadAllText(LastUrlPath).Trim();
                if (saved.StartsWith("https://www.google.com/", StringComparison.OrdinalIgnoreCase) ||
                    saved.StartsWith("https://google.com/", StringComparison.OrdinalIgnoreCase))
                {
                    return saved;
                }
            }
        }
        catch
        {
            // Fallback to HomeUrl
        }

        return Current.HomeUrl;
    }

    public static void SaveLastUrl(string? url)
    {
        if (string.IsNullOrWhiteSpace(url))
            return;

        if (!url.StartsWith("https://www.google.com/", StringComparison.OrdinalIgnoreCase) &&
            !url.StartsWith("https://google.com/", StringComparison.OrdinalIgnoreCase))
            return;

        try
        {
            Directory.CreateDirectory(DataDirectory);
            File.WriteAllText(LastUrlPath, url);
        }
        catch
        {
            // Non-fatal
        }
    }

    public static void SyncWindowsStartup(bool enabled)
    {
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(StartupRegPath, writable: true);
            if (key is null)
                return;

            if (enabled)
            {
                var exePath = Environment.ProcessPath;
                if (!string.IsNullOrWhiteSpace(exePath))
                    key.SetValue(StartupRegName, $"\"{exePath}\"");
            }
            else
            {
                key.DeleteValue(StartupRegName, throwOnMissingValue: false);
            }
        }
        catch
        {
            // Non-fatal
        }
    }
}
