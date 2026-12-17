using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Windows.Automation;

namespace AutoComputeHelperWin;

/// <summary>
/// Windows UI Automation tree (the AXUIElement equivalent), foreground-app
/// info, app listing and activation. Password elements (IsPassword) never
/// expose their value.
/// </summary>
public static class AutomationService
{
    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(IntPtr hWnd, System.Text.StringBuilder text, int count);

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

    private const int SW_RESTORE = 9;

    public static Dictionary<string, object?> FrontmostInfo()
    {
        var hwnd = GetForegroundWindow();
        string title = "";
        string processName = "";
        int pid = 0;
        if (hwnd != IntPtr.Zero)
        {
            var builder = new System.Text.StringBuilder(512);
            GetWindowText(hwnd, builder, builder.Capacity);
            title = builder.ToString();
            GetWindowThreadProcessId(hwnd, out uint processId);
            pid = (int)processId;
            try { processName = Process.GetProcessById(pid).ProcessName; }
            catch { processName = ""; }
        }
        return new Dictionary<string, object?>
        {
            ["name"] = processName,
            ["bundle_id"] = processName,
            ["process_name"] = processName,
            ["pid"] = pid,
            ["window_title"] = title,
        };
    }

    public static List<Dictionary<string, object?>> ListApps()
    {
        int frontPid = (int)((FrontmostInfo()["pid"] as int?) ?? 0);
        var result = new List<Dictionary<string, object?>>();
        foreach (var process in Process.GetProcesses())
        {
            try
            {
                if (process.MainWindowHandle == IntPtr.Zero) continue;
                result.Add(new Dictionary<string, object?>
                {
                    ["name"] = process.ProcessName,
                    ["bundle_id"] = process.ProcessName,
                    ["pid"] = process.Id,
                    ["active"] = process.Id == frontPid,
                });
            }
            catch { /* process exited mid-enumeration */ }
        }
        return result;
    }

    public static bool Activate(string? bundleId, string? name)
    {
        foreach (var process in Process.GetProcesses())
        {
            bool matches =
                (!string.IsNullOrEmpty(bundleId) && process.ProcessName.Equals(bundleId, StringComparison.OrdinalIgnoreCase)) ||
                (!string.IsNullOrEmpty(name) && process.ProcessName.Equals(name, StringComparison.OrdinalIgnoreCase) ||
                 process.MainWindowTitle.Equals(name ?? "", StringComparison.OrdinalIgnoreCase));
            if (!matches) continue;
            ShowWindow(process.MainWindowHandle, SW_RESTORE);
            return SetForegroundWindow(process.MainWindowHandle);
        }
        return false;
    }

    public static List<Dictionary<string, object?>> AxTree(int maxNodes, int maxDepth)
    {
        var nodes = new List<Dictionary<string, object?>>();
        AutomationElement? focused = null;
        try { focused = AutomationElement.FocusedElement; }
        catch { focused = null; }
        if (focused == null) return nodes;

        void Walk(AutomationElement element, int depth)
        {
            if (depth > maxDepth || nodes.Count >= maxNodes) return;
            bool secure = false;
            try { secure = element.Current.IsPassword; } catch { secure = false; }
            string value = "";
            if (!secure)
            {
                try
                {
                    if (element.TryGetCurrentPattern(ValuePattern.Pattern, out var pattern)
                        && pattern is ValuePattern vp)
                    {
                        value = vp.Current.Value ?? "";
                    }
                }
                catch { value = ""; }
            }
            var node = new Dictionary<string, object?>
            {
                ["role"] = element.Current.ControlType?.ProgrammaticName ?? "",
                ["title"] = element.Current.Name ?? "",
                ["value"] = value.Length > 200 ? value[..200] : value,
                ["secure"] = secure,
                ["depth"] = depth,
            };
            try
            {
                var rect = element.Current.BoundingRectangle;
                if (!double.IsInfinity(rect.X) && !double.IsInfinity(rect.Width))
                {
                    node["bounds"] = new Dictionary<string, object?>
                    {
                        ["x"] = rect.X, ["y"] = rect.Y,
                        ["width"] = rect.Width, ["height"] = rect.Height,
                    };
                }
            }
            catch { /* element vanished */ }
            nodes.Add(node);

            var walker = TreeWalker.ControlViewWalker;
            for (var child = walker.GetFirstChild(element); child != null; child = walker.GetNextSibling(child))
            {
                Walk(child, depth + 1);
            }
        }

        Walk(focused, 0);
        return nodes;
    }
}
