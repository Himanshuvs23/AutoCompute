using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;

namespace AutoComputeHelperWin;

/// <summary>
/// Virtual-screen capture as in-memory JPEG (base64). Frames are never
/// written to disk by the helper; the Python controller drops them after
/// each step (ephemeral-frame policy, docs/platforms.md).
/// </summary>
public static class CaptureService
{
    public static JsonObjectResult Capture(int maxWidth)
    {
        var front = AutomationService.FrontmostInfo();
        string processName = front["process_name"] as string ?? "";
        string title = front["window_title"] as string ?? "";
        if (SecurityService.IsSensitive(processName, title))
        {
            return new JsonObjectResult
            {
                ["blocked_sensitive_app"] = true,
                ["screenshot_b64"] = null,
                ["active_app"] = processName,
                ["window_title"] = "[blocked: sensitive app]",
            };
        }

        var bounds = SystemInformation.VirtualScreen;
        using var screenBitmap = new Bitmap(bounds.Width, bounds.Height);
        using (var graphics = Graphics.FromImage(screenBitmap))
        {
            graphics.CopyFromScreen(bounds.Location, Point.Empty, bounds.Size);
        }

        int targetWidth = Math.Min(maxWidth, bounds.Width);
        double scale = bounds.Width == 0 ? 1.0 : (double)targetWidth / bounds.Width;
        int targetHeight = Math.Max(1, (int)(bounds.Height * scale));
        using var scaled = new Bitmap(screenBitmap, new Size(targetWidth, targetHeight));
        using var stream = new MemoryStream();
        var jpegEncoder = ImageCodecInfo.GetImageEncoders().First(e => e.FormatID == ImageFormat.Jpeg.Guid);
        var encoderParams = new EncoderParameters(1);
        encoderParams.Param[0] = new EncoderParameter(Encoder.Quality, 75L);
        scaled.Save(stream, jpegEncoder, encoderParams);

        return new JsonObjectResult
        {
            ["blocked_sensitive_app"] = false,
            ["screenshot_b64"] = Convert.ToBase64String(stream.ToArray()),
            ["width_px"] = targetWidth,
            ["height_px"] = targetHeight,
            ["display_width_pt"] = bounds.Width,
            ["display_height_pt"] = bounds.Height,
            ["scale"] = scale,
            ["active_app"] = processName,
            ["bundle_id"] = processName,
            ["window_title"] = title,
        };
    }
}

/// Thin alias so callers can use object-initializer dictionaries uniformly.
public sealed class JsonObjectResult : Dictionary<string, object?>
{
}
