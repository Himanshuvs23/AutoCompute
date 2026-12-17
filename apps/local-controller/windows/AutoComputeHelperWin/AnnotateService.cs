using System.Drawing;
using System.Windows.Forms;

namespace AutoComputeHelperWin;

/// <summary>
/// Annotation overlay form (transparent, topmost, click-through) drawing
/// the agent's intended target: highlight rectangle + label. Runs on its
/// own STA thread with a message pump, like the macOS overlay window.
/// </summary>
public sealed class AnnotateService
{
    private readonly OverlayForm _form = new();
    private readonly Thread _thread;

    public AnnotateService()
    {
        _thread = new Thread(() =>
        {
            Application.Run(_form);
        })
        { IsBackground = true, Name = "annotate-ui" };
        _thread.SetApartmentState(ApartmentState.STA);
        _thread.Start();
    }

    public void Show(double x, double y, double width, double height, string label, string? color, int durationMs)
    {
        var rect = new RectangleF((float)x, (float)y, (float)width, (float)height);
        Color stroke = color == "red" ? Color.Red : color == "amber" ? Color.Orange : Color.LimeGreen;
        if (_form.InvokeRequired)
        {
            _form.BeginInvoke(new Action(() => _form.Display(rect, label, stroke, durationMs)));
        }
        else
        {
            _form.Display(rect, label, stroke, durationMs);
        }
    }

    public void Clear()
    {
        if (_form.InvokeRequired) _form.BeginInvoke(new Action(() => _form.Hide()));
        else _form.Hide();
    }

    private sealed class OverlayForm : Form
    {
        private RectangleF _rect = RectangleF.Empty;
        private string _label = "";
        private Color _stroke = Color.LimeGreen;
        private readonly System.Windows.Forms.Timer _hideTimer = new();

        public OverlayForm()
        {
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            TopMost = true;
            BackColor = Color.Magenta;
            TransparencyKey = Color.Magenta;
            DoubleBuffered = true;
            StartPosition = FormStartPosition.Manual;
            Bounds = SystemInformation.VirtualScreen;
            _hideTimer.Tick += (_, _) => { _hideTimer.Stop(); Hide(); };
        }

        public void Display(RectangleF rect, string label, Color stroke, int durationMs)
        {
            _rect = rect;
            _label = label;
            _stroke = stroke;
            _hideTimer.Stop();
            _hideTimer.Interval = Math.Max(50, durationMs);
            Show();
            Invalidate();
            _hideTimer.Start();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            if (_rect.Width <= 0 || _rect.Height <= 0) return;
            var screenRect = new RectangleF(
                _rect.X - Bounds.X, _rect.Y - Bounds.Y, _rect.Width, _rect.Height);
            using var pen = new Pen(_stroke, 3f);
            using var brush = new SolidBrush(Color.FromArgb(36, _stroke));
            e.Graphics.FillRectangle(brush, screenRect);
            e.Graphics.DrawRectangle(pen, screenRect.X, screenRect.Y, screenRect.Width, screenRect.Height);
            if (!string.IsNullOrEmpty(_label))
            {
                using var font = new Font(Font.FontFamily, 11f, FontStyle.Bold);
                var size = e.Graphics.MeasureString(_label, font);
                var labelRect = new RectangleF(screenRect.X, Math.Max(0, screenRect.Y - size.Height - 8), size.Width + 16, size.Height + 8);
                using var labelBrush = new SolidBrush(Color.FromArgb(210, Color.Black));
                e.Graphics.FillRectangle(labelBrush, labelRect);
                e.Graphics.DrawString(_label, font, Brushes.White, new PointF(labelRect.X + 8, labelRect.Y + 4));
            }
        }

        protected override bool ShowWithoutActivation => true;
    }
}
