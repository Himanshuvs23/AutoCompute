using System.Runtime.InteropServices;

namespace AutoComputeHelperWin;

/// <summary>
/// Synthetic input via SendInput. Every event carries dwExtraInfo =
/// 0xA1A9E47 so the low-level hooks can tell agent input from the human's
/// (same tagging contract as macOS CGEventSourceUserData).
/// </summary>
public static class InputService
{
    public const ulong AgentTag = 0xA1A9E47;

    private const int INPUT_MOUSE = 0;
    private const int INPUT_KEYBOARD = 1;
    private const uint MOUSEEVENTF_MOVE = 0x0001;
    private const uint MOUSEEVENTF_LEFTDOWN = 0x0002;
    private const uint MOUSEEVENTF_LEFTUP = 0x0004;
    private const uint MOUSEEVENTF_RIGHTDOWN = 0x0008;
    private const uint MOUSEEVENTF_RIGHTUP = 0x0010;
    private const uint MOUSEEVENTF_ABSOLUTE = 0x8000;
    private const uint MOUSEEVENTF_VIRTUALDESK = 0x4000;
    private const uint MOUSEEVENTF_WHEEL = 0x0800;
    private const uint KEYEVENTF_KEYUP = 0x0002;
    private const uint KEYEVENTF_UNICODE = 0x0004;

    [StructLayout(LayoutKind.Sequential)]
    private struct MOUSEINPUT
    {
        public int dx;
        public int dy;
        public uint mouseData;
        public uint dwFlags;
        public uint time;
        public UIntPtr dwExtraInfo;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct KEYBDINPUT
    {
        public ushort wVk;
        public ushort wScan;
        public uint dwFlags;
        public uint time;
        public UIntPtr dwExtraInfo;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct HARDWAREINPUT
    {
        public uint uMsg;
        public ushort wParamL;
        public ushort wParamH;
    }

    [StructLayout(LayoutKind.Explicit)]
    private struct InputUnion
    {
        [FieldOffset(0)] public MOUSEINPUT mi;
        [FieldOffset(0)] public KEYBDINPUT ki;
        [FieldOffset(0)] public HARDWAREINPUT hi;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct INPUT
    {
        public int type;
        public InputUnion U;
    }

    [DllImport("user32.dll", SetLastError = true)]
    private static extern uint SendInput(uint nInputs, INPUT[] pInputs, int cbSize);

    private static void Send(InputUnion union, int type)
    {
        var input = new INPUT { type = type, U = union };
        SendInput(1, new[] { input }, Marshal.SizeOf<INPUT>());
    }

    private static (int X, int Y) ToAbsolute(double x, double y)
    {
        var vs = SystemInformation.VirtualScreen;
        double ax = (x - vs.Left) * 65535.0 / Math.Max(1, vs.Width - 1);
        double ay = (y - vs.Top) * 65535.0 / Math.Max(1, vs.Height - 1);
        return ((int)Math.Clamp(ax, 0, 65535), (int)Math.Clamp(ay, 0, 65535));
    }

    private static void MouseMove(double x, double y)
    {
        var (ax, ay) = ToAbsolute(x, y);
        Send(new InputUnion
        {
            mi = new MOUSEINPUT
            {
                dx = ax, dy = ay, dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                dwExtraInfo = (UIntPtr)AgentTag,
            }
        }, INPUT_MOUSE);
    }

    public static void Move(double x, double y) => MouseMove(x, y);

    public static void Click(double x, double y, bool rightButton, bool doubleClick)
    {
        MouseMove(x, y);
        uint down = rightButton ? MOUSEEVENTF_RIGHTDOWN : MOUSEEVENTF_LEFTDOWN;
        uint up = rightButton ? MOUSEEVENTF_RIGHTUP : MOUSEEVENTF_LEFTUP;
        int times = doubleClick ? 2 : 1;
        for (int i = 0; i < times; i++)
        {
            Send(new InputUnion { mi = new MOUSEINPUT { dwFlags = down, dwExtraInfo = (UIntPtr)AgentTag } }, INPUT_MOUSE);
            Thread.Sleep(10);
            Send(new InputUnion { mi = new MOUSEINPUT { dwFlags = up, dwExtraInfo = (UIntPtr)AgentTag } }, INPUT_MOUSE);
            if (doubleClick) Thread.Sleep(80);
        }
    }

    public static void Drag(double fromX, double fromY, double toX, double toY, int steps)
    {
        MouseMove(fromX, fromY);
        Send(new InputUnion { mi = new MOUSEINPUT { dwFlags = MOUSEEVENTF_LEFTDOWN, dwExtraInfo = (UIntPtr)AgentTag } }, INPUT_MOUSE);
        int clamped = Math.Clamp(steps, 1, 60);
        for (int i = 1; i <= clamped; i++)
        {
            double t = (double)i / clamped;
            MouseMove(fromX + (toX - fromX) * t, fromY + (toY - fromY) * t);
            Thread.Sleep(16);
        }
        Send(new InputUnion { mi = new MOUSEINPUT { dwFlags = MOUSEEVENTF_LEFTUP, dwExtraInfo = (UIntPtr)AgentTag } }, INPUT_MOUSE);
    }

    public static int TypeText(string text)
    {
        int count = 0;
        foreach (char ch in text)
        {
            foreach (bool keyUp in new[] { false, true })
            {
                Send(new InputUnion
                {
                    ki = new KEYBDINPUT
                    {
                        wVk = 0,
                        wScan = ch,
                        dwFlags = KEYEVENTF_UNICODE | (keyUp ? KEYEVENTF_KEYUP : 0u),
                        dwExtraInfo = (UIntPtr)AgentTag,
                    }
                }, INPUT_KEYBOARD);
            }
            count++;
        }
        return count;
    }

    private static readonly Dictionary<string, ushort> Keycodes = new()
    {
        ["a"] = 0x41, ["b"] = 0x42, ["c"] = 0x43, ["d"] = 0x44, ["e"] = 0x45, ["f"] = 0x46,
        ["g"] = 0x47, ["h"] = 0x48, ["i"] = 0x49, ["j"] = 0x4A, ["k"] = 0x4B, ["l"] = 0x4C,
        ["m"] = 0x4D, ["n"] = 0x4E, ["o"] = 0x4F, ["p"] = 0x50, ["q"] = 0x51, ["r"] = 0x52,
        ["s"] = 0x53, ["t"] = 0x54, ["u"] = 0x55, ["v"] = 0x56, ["w"] = 0x57, ["x"] = 0x58,
        ["y"] = 0x59, ["z"] = 0x5A,
        ["0"] = 0x30, ["1"] = 0x31, ["2"] = 0x32, ["3"] = 0x33, ["4"] = 0x34,
        ["5"] = 0x35, ["6"] = 0x36, ["7"] = 0x37, ["8"] = 0x38, ["9"] = 0x39,
        ["return"] = 0x0D, ["enter"] = 0x0D, ["esc"] = 0x1B, ["escape"] = 0x1B,
        ["space"] = 0x20, ["tab"] = 0x09, ["backspace"] = 0x08, ["delete"] = 0x2E,
        ["left"] = 0x25, ["up"] = 0x26, ["right"] = 0x27, ["down"] = 0x28,
    };

    private static readonly Dictionary<string, ushort> Modifiers = new()
    {
        ["ctrl"] = 0x11, ["control"] = 0x11,
        ["alt"] = 0x12, ["option"] = 0x12,
        ["shift"] = 0x10,
        ["win"] = 0x5B, ["cmd"] = 0x5B, ["command"] = 0x5B,
    };

    private static void Key(ushort vk, bool keyUp)
    {
        Send(new InputUnion
        {
            ki = new KEYBDINPUT
            {
                wVk = vk,
                dwFlags = keyUp ? KEYEVENTF_KEYUP : 0u,
                dwExtraInfo = (UIntPtr)AgentTag,
            }
        }, INPUT_KEYBOARD);
    }

    public static List<string> Hotkey(List<string> keys)
    {
        var pressed = new List<string>();
        var codes = new List<ushort>();
        foreach (string raw in keys)
        {
            string key = raw.ToLowerInvariant();
            if (Modifiers.TryGetValue(key, out ushort mod)) { Key(mod, false); pressed.Add(raw); codes.Add(mod); }
            else if (Keycodes.TryGetValue(key, out ushort code)) { pressed.Add(raw); }
            if (Keycodes.TryGetValue(key, out ushort main)) codes.Add(main);
        }
        // main keys down/up (modifiers already pressed above were recorded too)
        var mainCodes = codes.Where(c => !Modifiers.Values.Contains(c)).ToList();
        foreach (ushort code in mainCodes) Key(code, false);
        foreach (ushort code in mainCodes.AsEnumerable().Reverse()) Key(code, true);
        foreach (ushort mod in codes.Where(c => Modifiers.Values.Contains(c)).AsEnumerable().Reverse()) Key(mod, true);
        return pressed;
    }

    public static void Scroll(int dx, int dy)
    {
        if (dy != 0)
        {
            Send(new InputUnion
            {
                mi = new MOUSEINPUT { mouseData = unchecked((uint)(-dy * 120)), dwFlags = MOUSEEVENTF_WHEEL, dwExtraInfo = (UIntPtr)AgentTag }
            }, INPUT_MOUSE);
        }
        if (dx != 0)
        {
            Send(new InputUnion
            {
                mi = new MOUSEINPUT { mouseData = unchecked((uint)(-dx * 120)), dwFlags = 0x0800 | 0x1000, dwExtraInfo = (UIntPtr)AgentTag }
            }, INPUT_MOUSE);
        }
    }
}
