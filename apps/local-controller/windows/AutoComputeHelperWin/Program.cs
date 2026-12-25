using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace AutoComputeHelperWin;

/// <summary>
/// AutoComputeHelperWin: Windows 11 native GUI controller speaking the same
/// JSON-lines protocol v2 as the macOS Swift helper
/// (packages/protocol/v2/README.md). stdin = commands, stdout = responses
/// + takeover/cursor events. DPI-aware so coordinates are physical pixels.
/// </summary>
public sealed class HelperController
{
    private readonly object _emitLock = new();
    private readonly AnnotateService _annotator = new();
    public (double X, double Y)? LastSynthetic { get; private set; }
    public volatile bool AgentActive;
    private volatile int _activityGeneration;

    public void NoteSynthetic(double x, double y)
    {
        LastSynthetic = (x, y);
        _consecutivePhysicalMoves = 0;
    }

    public void NoteActivity()
    {
        AgentActive = true;
        int generation = ++_activityGeneration;
        Task.Run(async () =>
        {
            await Task.Delay(3000);
            if (_activityGeneration == generation) AgentActive = false;
        });
    }

    private int _consecutivePhysicalMoves;
    public int RegisterPhysicalMove(double distance)
    {
        if (distance > 25) _consecutivePhysicalMoves++;
        else _consecutivePhysicalMoves = 0;
        return _consecutivePhysicalMoves;
    }

    public void Emit(JsonObject obj)
    {
        string line = obj.ToJsonString();
        lock (_emitLock)
        {
            Console.Out.WriteLine(line);
            Console.Out.Flush();
        }
    }

    public void EmitTakeover(string reason, double x, double y)
    {
        Emit(new JsonObject
        {
            ["type"] = "takeover",
            ["reason"] = reason,
            ["x"] = x,
            ["y"] = y,
        });
    }

    private void Respond(string id, bool ok, JsonObject? result = null, string? error = null, string? message = null)
    {
        var obj = new JsonObject { ["id"] = id, ["ok"] = ok };
        if (result != null) obj["result"] = result;
        if (error != null) obj["error"] = error;
        if (message != null) obj["message"] = message;
        Emit(obj);
    }

    private static string Str(JsonObject args, string key) => args[key]?.GetValue<string>() ?? "";
    private static double Num(JsonObject args, string key) => args[key]?.GetValue<double>() ?? 0;
    private static bool Flag(JsonObject args, string key) => args[key]?.GetValue<bool>() ?? false;

    public void Handle(string line)
    {
        JsonObject? request;
        try { request = JsonNode.Parse(line) as JsonObject; }
        catch { return; }
        if (request == null) return;
        string id = request["id"]?.GetValue<string>() ?? "";
        string cmd = request["cmd"]?.GetValue<string>() ?? "";
        var args = request["args"] as JsonObject ?? new JsonObject();

        try
        {
            switch (cmd)
            {
                case "ping":
                    Respond(id, true, new JsonObject
                    {
                        ["pong"] = true,
                        ["version"] = "2.0.0",
                        ["platform"] = "win32",
                        ["min_os"] = "Windows 11 (build 22000+)",
                        ["arch"] = Environment.GetEnvironmentVariable("PROCESSOR_ARCHITECTURE") ?? "x64",
                    });
                    break;
                case "permissions":
                case "request_permissions":
                    Respond(id, true, JsonObject.FromJsonString(JsonSerializer.Serialize(PermissionsService.Statuses())));
                    break;
                case "capture":
                {
                    int maxWidth = (int)Num(args, "max_width");
                    var result = CaptureService.Capture(maxWidth > 0 ? maxWidth : 1600);
                    Respond(id, true, JsonObject.FromJsonString(JsonSerializer.Serialize(result)));
                    break;
                }
                case "ax_tree":
                {
                    int maxNodes = (int)Num(args, "max_nodes");
                    int maxDepth = (int)Num(args, "max_depth");
                    var nodes = AutomationService.AxTree(maxNodes > 0 ? maxNodes : 150, maxDepth > 0 ? maxDepth : 5);
                    var front = AutomationService.FrontmostInfo();
                    var result = new JsonObject
                    {
                        ["nodes"] = JsonSerializer.SerializeToNode(nodes),
                        ["name"] = front["name"] as string,
                        ["window_title"] = front["window_title"] as string,
                    };
                    Respond(id, true, result);
                    break;
                }
                case "list_apps":
                    Respond(id, true, new JsonObject { ["apps"] = JsonSerializer.SerializeToNode(AutomationService.ListApps()) });
                    break;
                case "activate_app":
                {
                    bool ok = AutomationService.Activate(args["bundle_id"]?.GetValue<string>(), args["name"]?.GetValue<string>());
                    Respond(id, ok, new JsonObject { ["activated"] = ok },
                            ok ? null : "app_not_found", ok ? null : "app not found or not running");
                    break;
                }
                case "mouse_move":
                    NoteActivity();
                {
                    double x = Num(args, "x"), y = Num(args, "y");
                    NoteSynthetic(x, y);
                    InputService.Move(x, y);
                    Emit(new JsonObject { ["type"] = "cursor", ["x"] = x, ["y"] = y, ["label"] = Str(args, "label"), ["state"] = "acting" });
                    Respond(id, true, new JsonObject { ["moved"] = true });
                    break;
                }
                case "mouse_click":
                    NoteActivity();
                {
                    double x = Num(args, "x"), y = Num(args, "y");
                    NoteSynthetic(x, y);
                    InputService.Click(x, y, Str(args, "button") == "right", Flag(args, "double"));
                    Emit(new JsonObject { ["type"] = "cursor", ["x"] = x, ["y"] = y, ["label"] = Str(args, "label"), ["state"] = "acting" });
                    Respond(id, true, new JsonObject { ["clicked"] = true });
                    break;
                }
                case "mouse_drag":
                    NoteActivity();
                {
                    NoteSynthetic(Num(args, "from_x"), Num(args, "from_y"));
                    InputService.Drag(Num(args, "from_x"), Num(args, "from_y"), Num(args, "to_x"), Num(args, "to_y"),
                                      (int)Num(args, "steps"));
                    NoteSynthetic(Num(args, "to_x"), Num(args, "to_y"));
                    Respond(id, true, new JsonObject { ["dragged"] = true });
                    break;
                }
                case "type_text":
                    NoteActivity();
                {
                    int typed = InputService.TypeText(Str(args, "text"));
                    Respond(id, true, new JsonObject { ["typed"] = typed });
                    break;
                }
                case "hotkey":
                    NoteActivity();
                {
                    var keys = (args["keys"] as JsonArray)?.Select(n => n?.GetValue<string>() ?? "").ToList() ?? new List<string>();
                    var pressed = InputService.Hotkey(keys);
                    Respond(id, true, new JsonObject { ["pressed"] = JsonSerializer.SerializeToNode(pressed) });
                    break;
                }
                case "scroll":
                    NoteActivity();
                    InputService.Scroll((int)Num(args, "dx"), (int)Num(args, "dy"));
                    Respond(id, true, new JsonObject { ["scrolled"] = true });
                    break;
                case "annotate":
                {
                    int duration = (int)Num(args, "duration_ms");
                    _annotator.Show(Num(args, "x"), Num(args, "y"), Num(args, "width"), Num(args, "height"),
                                    Str(args, "label"), args["color"]?.GetValue<string>(), duration > 0 ? duration : 600);
                    Respond(id, true, new JsonObject { ["shown"] = true });
                    break;
                }
                case "annotate_clear":
                    _annotator.Clear();
                    Respond(id, true, new JsonObject { ["cleared"] = true });
                    break;
                case "keychain_put":
                {
                    bool stored = SecurityService.KeychainPut(Str(args, "account"), Str(args, "secret"));
                    Respond(id, stored, new JsonObject { ["stored"] = stored },
                            stored ? null : "internal_error", stored ? null : "secret store failed");
                    break;
                }
                case "keychain_get":
                {
                    string? secret = SecurityService.KeychainGet(Str(args, "account"));
                    var result = new JsonObject { ["found"] = secret != null };
                    if (secret != null) result["secret"] = secret;
                    Respond(id, true, result);
                    break;
                }
                case "keychain_delete":
                    Respond(id, true, new JsonObject { ["deleted"] = SecurityService.KeychainDelete(Str(args, "account")) });
                    break;
                case "trash":
                {
                    string trashPath = Str(args, "path");
                    try
                    {
                        // Trash-only deletion via the Recycle Bin (recoverable).
                        // Permanent delete intentionally does not exist here.
                        Microsoft.VisualBasic.FileIO.FileSystem.DeleteFile(
                            trashPath,
                            Microsoft.VisualBasic.FileIO.UIOption.OnlyErrorDialogs,
                            Microsoft.VisualBasic.FileIO.RecycleOption.SendToRecycleBin);
                        Respond(id, true, new JsonObject { ["trashed"] = true, ["path"] = trashPath });
                    }
                    catch (Exception ex)
                    {
                        Respond(id, false, null, "internal_error", $"trash failed: {ex.Message}");
                    }
                    break;
                }
                case "secure_confirm":
                {
                    string reason = Str(args, "reason");
                    bool approved = SecurityService.ConfirmHello(
                        string.IsNullOrEmpty(reason) ? "AutoCompute needs your confirmation" : reason);
                    Respond(id, true, new JsonObject { ["approved"] = approved });
                    break;
                }
                default:
                    Respond(id, false, null, "invalid_args", $"unknown command: {cmd}");
                    break;
            }
        }
        catch (Exception ex)
        {
            Respond(id, false, null, "internal_error", ex.Message);
        }
    }
}

public static class Program
{
    [DllImport("user32.dll")]
    private static extern bool SetProcessDPIAware();

    [STAThread]
    public static int Main()
    {
        // Physical-pixel coordinates everywhere (matches screenshot pixels).
        SetProcessDPIAware();

        var controller = new HelperController();
        new HooksService(controller).Start();

        string? line;
        while ((line = Console.ReadLine()) != null)
        {
            string trimmed = line.Trim();
            if (trimmed.Length > 0) controller.Handle(trimmed);
        }
        return 0;
    }
}
