using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace AutoComputeHelperWin;

/// <summary>
/// Low-level mouse/keyboard hooks on a dedicated STA message-pump thread.
/// Events whose dwExtraInfo equals <see cref="InputService.AgentTag"/> are
/// the agent's own synthetic input; anything else is the physical human
/// and triggers a takeover event (plane hover / cursor fight / click / key).
/// </summary>
public sealed class HooksService
{
    private const int WH_MOUSE_LL = 14;
    private const int WH_KEYBOARD_LL = 13;
    private const int WM_MOUSEMOVE = 0x0200;
    private const int WM_LBUTTONDOWN = 0x0201;
    private const int WM_RBUTTONDOWN = 0x0204;
    private const int WM_MOUSEWHEEL = 0x020A;
    private const int WM_KEYDOWN = 0x0100;
    private const int WM_SYSKEYDOWN = 0x0104;

    private delegate IntPtr LowLevelHookProc(int nCode, IntPtr wParam, IntPtr lParam);

    [DllImport("user32.dll", SetLastError = true)]
    private static extern IntPtr SetWindowsHookEx(int idHook, LowLevelHookProc lpfn, IntPtr hMod, uint dwThreadId);

    [DllImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool UnhookWindowsHookEx(IntPtr hhk);

    [DllImport("user32.dll")]
    private static extern IntPtr CallNextHookEx(IntPtr hhk, int nCode, IntPtr wParam, IntPtr lParam);

    [DllImport("kernel32.dll", CharSet = CharSet.Auto, SetLastError = true)]
    private static extern IntPtr GetModuleHandle(string lpModuleName);

    [StructLayout(LayoutKind.Sequential)]
    private struct POINT { public int x; public int y; }

    [StructLayout(LayoutKind.Sequential)]
    private struct MSLLHOOKSTRUCT
    {
        public POINT pt;
        public uint mouseData;
        public uint flags;
        public uint time;
        public UIntPtr dwExtraInfo;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct KBDLLHOOKSTRUCT
    {
        public uint vkCode;
        public uint scanCode;
        public uint flags;
        public uint time;
        public UIntPtr dwExtraInfo;
    }

    private readonly HelperController _controller;
    private IntPtr _mouseHook = IntPtr.Zero;
    private IntPtr _keyboardHook = IntPtr.Zero;
    private bool _grabEmitted;

    public HooksService(HelperController controller)
    {
        _controller = controller;
    }

    public void Start()
    {
        var thread = new Thread(() =>
        {
            using var form = new Form { Opacity = 0, ShowInTaskbar = false, WindowState = FormWindowState.Minimized };
            form.Load += (_, _) =>
            {
                IntPtr hMod = GetModuleHandle(Process.GetCurrentProcess().ProcessName);
                _mouseHook = SetWindowsHookEx(WH_MOUSE_LL, MouseHook, hMod, 0);
                _keyboardHook = SetWindowsHookEx(WH_KEYBOARD_LL, KeyboardHook, hMod, 0);
                if (_mouseHook == IntPtr.Zero || _keyboardHook == IntPtr.Zero)
                {
                    Debug.WriteLine($"[autocompute-helper-win] hook install failed: {Marshal.GetLastWin32Error()}");
                }
            };
            Application.Run(form);
            if (_mouseHook != IntPtr.Zero) UnhookWindowsHookEx(_mouseHook);
            if (_keyboardHook != IntPtr.Zero) UnhookWindowsHookEx(_keyboardHook);
        })
        { IsBackground = true, Name = "hooks-pump" };
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
    }

    private IntPtr MouseHook(int nCode, IntPtr wParam, IntPtr lParam)
    {
        if (nCode >= 0)
        {
            var data = Marshal.PtrToStructure<MSLLHOOKSTRUCT>(lParam);
            if (data.dwExtraInfo == (UIntPtr)InputService.AgentTag)
            {
                _grabEmitted = false;
                if (_controller.LastSynthetic is { } synth)
                {
                    _controller.NoteSynthetic(data.pt.x, data.pt.y);
                }
                _ = synth;
            }
            else if (_controller.AgentActive)
            {
                int msg = wParam.ToInt32();
                if (msg == WM_MOUSEMOVE)
                {
                    if (data.pt.y < 8 && !(_controller.LastSynthetic is { } near && Math.Abs(data.pt.y - near.Y) < 25))
                    {
                        _controller.EmitTakeover("hover_plane", data.pt.x, data.pt.y);
                    }
                    else if (!_grabEmitted && _controller.LastSynthetic is { } last)
                    {
                        double dx = data.pt.x - last.X;
                        double dy = data.pt.y - last.Y;
                        if (_controller.RegisterPhysicalMove(Math.Sqrt(dx * dx + dy * dy)) >= 3)
                        {
                            _grabEmitted = true;
                            _controller.EmitTakeover("physical_mouse", data.pt.x, data.pt.y);
                        }
                    }
                }
                else if (msg is WM_LBUTTONDOWN or WM_RBUTTONDOWN)
                {
                    _controller.EmitTakeover("physical_mouse", data.pt.x, data.pt.y);
                }
            }
        }
        return CallNextHookEx(_mouseHook, nCode, wParam, lParam);
    }

    private IntPtr KeyboardHook(int nCode, IntPtr wParam, IntPtr lParam)
    {
        if (nCode >= 0)
        {
            int msg = wParam.ToInt32();
            if (msg is WM_KEYDOWN or WM_SYSKEYDOWN)
            {
                var data = Marshal.PtrToStructure<KBDLLHOOKSTRUCT>(lParam);
                if (data.dwExtraInfo != (UIntPtr)InputService.AgentTag && _controller.AgentActive)
                {
                    _controller.EmitTakeover("physical_keyboard", 0, 0);
                }
            }
        }
        return CallNextHookEx(_keyboardHook, nCode, wParam, lParam);
    }
}
