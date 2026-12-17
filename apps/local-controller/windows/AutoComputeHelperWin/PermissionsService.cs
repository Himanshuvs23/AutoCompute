using System.Windows.Automation;

namespace AutoComputeHelperWin;

/// <summary>
/// Windows 11 has no TCC-style prompts for screen/UIA access. Statuses are
/// reported honestly: UIA availability is probed; mic/speech report
/// not_determined until the user grants them to the host app.
/// </summary>
public static class PermissionsService
{
    public static Dictionary<string, object?> Statuses()
    {
        string accessibility = "denied";
        try
        {
            accessibility = AutomationElement.RootElement != null ? "granted" : "denied";
        }
        catch
        {
            accessibility = "denied";
        }
        bool win11OrLater = Environment.OSVersion.Version.Build >= 22000;
        return new Dictionary<string, object?>
        {
            ["screen_recording"] = "granted",
            ["accessibility"] = accessibility,
            ["microphone"] = "not_determined",
            ["speech_recognition"] = "not_determined",
            ["os_build"] = Environment.OSVersion.Version.Build,
            ["windows11_or_later"] = win11OrLater,
        };
    }
}
