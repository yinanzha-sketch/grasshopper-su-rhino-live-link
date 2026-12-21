// Generates dist/GhSuLink.rui: the GhSuLink toolbar (8 icon buttons), its
// light/dark SVG icons and the PNG bitmap strips Rhino falls back to.
// With --su-icons <dir> it also writes the same icons as standalone SVGs for
// the SketchUp GhSuLink toolbar (sketchup-plugin/gh_sync_su/icons).
//
//     dotnet run --project tools/IconGen -- <output.rui> [preview.png] [--su-icons <dir>]
//
// Icons are described once as primitives and rendered twice: vector for the
// <icons> section (theme aware) and rasterized for <bitmaps> (legacy/fallback).

using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Globalization;
using System.Text;

namespace IconGen;

enum InkKind { Fg, Acc }

abstract class Prim { public InkKind Ink; }

sealed class Poly : Prim
{
    public double[] Pts;
    public bool Closed;
    public double Width = 1.8;
}

sealed class FillPoly : Prim
{
    public double[] Pts;
}

sealed class Circ : Prim
{
    public double Cx, Cy, R;
    public bool Filled;
    public double Width = 1.8;
}

sealed class ArcP : Prim
{
    public double Cx, Cy, R, Start, Sweep;
    public double Width = 1.8;
}

sealed record Btn(string Zh, string En, string ZhTip, string EnTip, string Script, string Icon);

static class Program
{
    // Fixed GUIDs: Rhino ties user toolbar state to these, so they must stay
    // stable across regenerations.
    const string PluginGuid = "9c4e1a2b-7d3f-4b58-8e61-a2c5f0d93b47";
    const string RuiGuid = "5b147301-8e81-4f7c-b093-72c33b34d6bc";
    const string MenuGuid = "c05ca346-a70c-466b-bfcd-c3369007139d";
    const string GroupGuid = "f257a85d-c048-45fe-afcc-9696e09e162b";
    const string GroupItemGuid = "e86a6277-c1a5-47b8-9b0e-5494f1e05b31";
    const string DockGuid64 = "0403666a-dac7-4c87-88d9-d79acb721463";
    const string ToolbarGuid = "6657267a-3d0b-49fa-b20e-b1ef9489caf2";

    static readonly string[] MacroGuids =
    {
        "d8914f94-5040-4277-a70a-fbc14abae7b2",
        "83bc9bb3-39d3-4537-bc46-584ec3856493",
        "7c1e5a40-9b2d-4f6e-8a13-5d9c2e7b4f60",
        "4d6a6f45-d4a0-4203-a743-6f0a9d8f557d",
        "21059e99-7915-46ce-9d03-2ab1a037cc20",
        "6b45f73e-ba3e-43e8-b2f4-2b5a56746d4d",
        "0e7b79b2-67ea-4537-be09-218e2be99a7b",
        "5a5d1015-4d97-463a-9092-68c5ea199997",
        "e34892ae-10b9-474b-b4ad-d2cbb85c56c7",
    };

    static readonly string[] ItemGuids =
    {
        "0c3fba4b-1131-40c9-a181-5346f3171115",
        "9128d5b9-e6b7-4ba1-8717-b86754433294",
        "3f8b2c61-4d7a-4e95-b2c8-6a1d9e4f7b32",
        "38ca9f33-73a4-4b3d-b4e7-1d0054b423ef",
        "f4e56fa4-0607-4584-ae79-cfcbe1e7e4d9",
        "c269acf3-9ca0-41a7-8b29-2d060906278a",
        "364fc90f-60d2-447b-be07-ce26880e7ea7",
        "2e6b9886-ad19-4a92-ab4b-855f2c927ddf",
        "b9e8b89b-5949-4886-abcb-09bf924d636c",
    };

    static readonly string[] IconGuids =
    {
        "d9633336-8317-4bb6-9ec2-e9aaca3c0350",
        "78f4af66-8341-41fe-adad-0748b69417cf",
        "9e4d7f12-6a3b-4c85-9f21-7b3c8d5e1a48",
        "b887ff47-3e3d-4029-9034-27e876d1bc34",
        "b1568656-779e-4bfd-8dd3-33d952d467e8",
        "b28be2d4-bd89-4886-afd3-ed1317f8ad4d",
        "f13697e9-14d7-4d80-85a5-58f165f39a66",
        "1d6f5b9a-b543-41c3-9441-99b1eb36ba1e",
        "2e5c578e-ee49-44fd-81fb-b3c263915ec9",
    };

    static readonly Btn[] Buttons =
    {
        new("状态", "Status",
            "查看 SU→Rhino / Rhino→SU / GH→SU 三路状态（SuLinkStatus）",
            "Show live link status (SuLinkStatus)",
            "_SuLinkStatus", "status"),
        new("校准", "Align",
            "检查 SU / Rhino 坐标校准是否过期（SuLinkAlign）",
            "Check SU / Rhino coordinate calibration (SuLinkAlign)",
            "_SuLinkAlign", "align"),
        new("轴网对位", "Grid align",
            "先发 SU 轴网到 Rhino，与本地轴网比对标定定位（SuLinkGrid）",
            "Compare the SketchUp grid with the local Rhino grid (SuLinkGrid)",
            "_SuLinkGrid", "grid"),
        new("Rhino → SU", "Rhino → SU",
            "把 Rhino 里选中的物体推去 SketchUp（SuLinkRhino）",
            "Push selected Rhino objects to SketchUp (SuLinkRhino)",
            "_SuLinkRhino", "rhino_push"),
        new("GH → SU", "GH → SU",
            "把 GH 画布上选中的电池推去 SketchUp（SuLinkPush）",
            "Push selected Grasshopper components to SketchUp (SuLinkPush)",
            "_SuLinkPush", "gh_push"),
        new("Rhino 自动", "Rhino live",
            "开关：Rhino 选区变化时自动推去 SketchUp（SuLinkRhinoLive）",
            "Toggle auto push on Rhino selection change (SuLinkRhinoLive)",
            "_SuLinkRhinoLive", "rhino_live"),
        new("GH 自动", "GH live",
            "开关：每次 GH 求解自动推全量（SuLinkLive）",
            "Toggle auto push on every Grasshopper solve (SuLinkLive)",
            "_SuLinkLive", "gh_live"),
        new("监听 开", "Listen on",
            "启动 SketchUp → Rhino 监听（SuLinkOn）",
            "Start the SketchUp → Rhino listener (SuLinkOn)",
            "_SuLinkOn", "listen_on"),
        new("监听 关", "Listen off",
            "停止 SketchUp → Rhino 监听（SuLinkOff）",
            "Stop the SketchUp → Rhino listener (SuLinkOff)",
            "_SuLinkOff", "listen_off"),
    };

    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

    static int Main(string[] args)
    {
        string suIconsDir = null;
        var positional = new List<string>();
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == "--su-icons" && i + 1 < args.Length)
            {
                suIconsDir = args[++i];
            }
            else
            {
                positional.Add(args[i]);
            }
        }

        var ruiPath = positional.Count > 0
            ? positional[0]
            : Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "..", "dist", "GhSuLink.rui"));
        var previewPath = positional.Count > 1 ? positional[1] : null;

        var rui = BuildRui();
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(ruiPath)));
        File.WriteAllText(ruiPath, rui, new UTF8Encoding(false));
        Console.WriteLine("wrote " + Path.GetFullPath(ruiPath) + " (" + rui.Length + " chars)");

        if (previewPath != null)
        {
            WritePreview(previewPath);
            Console.WriteLine("wrote " + Path.GetFullPath(previewPath));
        }
        if (suIconsDir != null)
        {
            WriteSuIcons(suIconsDir);
        }
        return 0;
    }

    // ------------------------------------------------------------------ icons

    static double Rad(double deg) => deg * Math.PI / 180.0;

    static Poly Ln(double x1, double y1, double x2, double y2, InkKind ink, double w = 1.8)
        => new() { Pts = new[] { x1, y1, x2, y2 }, Ink = ink, Width = w };

    static Poly Polyline(double[] pts, bool closed, InkKind ink, double w = 1.8)
        => new() { Pts = pts, Closed = closed, Ink = ink, Width = w };

    static Poly Rect(double x, double y, double w, double h, InkKind ink, double stroke = 1.8)
        => Polyline(new[] { x, y, x + w, y, x + w, y + h, x, y + h }, true, ink, stroke);

    static FillPoly Fill(double[] pts, InkKind ink) => new() { Pts = pts, Ink = ink };

    static Circ Stroke(double cx, double cy, double r, InkKind ink, double w = 1.8)
        => new() { Cx = cx, Cy = cy, R = r, Ink = ink, Width = w };

    static Circ Dot(double cx, double cy, double r, InkKind ink)
        => new() { Cx = cx, Cy = cy, R = r, Filled = true, Ink = ink };

    static ArcP Arc(double cx, double cy, double r, double start, double sweep, InkKind ink, double w = 1.8)
        => new() { Cx = cx, Cy = cy, R = r, Start = start, Sweep = sweep, Ink = ink, Width = w };

    static FillPoly ArcHead(double cx, double cy, double r, double endDeg, double sweepSign, InkKind ink,
        double len = 2.5, double half = 2.0, double pull = 0.5)
    {
        var a = Rad(endDeg);
        var px = cx + r * Math.Cos(a);
        var py = cy + r * Math.Sin(a);
        var dx = -Math.Sin(a) * sweepSign;
        var dy = Math.Cos(a) * sweepSign;
        var tx = px + dx * len;
        var ty = py + dy * len;
        var bx = px - dx * pull;
        var by = py - dy * pull;
        var nx = -dy;
        var ny = dx;
        return Fill(new[]
        {
            tx, ty,
            bx + nx * half, by + ny * half,
            bx - nx * half, by - ny * half,
        }, ink);
    }

    // Isometric cube outline plus its inner Y edges.
    static IEnumerable<Prim> Cube(double cx, double cy, double rx, double h, InkKind ink, double w, double spokeW)
    {
        var q = h / 2;
        var t = new[] { cx, cy - h };
        var ur = new[] { cx + rx, cy - q };
        var lr = new[] { cx + rx, cy + q };
        var b = new[] { cx, cy + h };
        var ll = new[] { cx - rx, cy + q };
        var ul = new[] { cx - rx, cy - q };

        yield return Polyline(new[] { t[0], t[1], ur[0], ur[1], lr[0], lr[1], b[0], b[1], ll[0], ll[1], ul[0], ul[1] }, true, ink, w);
        yield return Polyline(new[] { cx, cy, ur[0], ur[1] }, false, ink, spokeW);
        yield return Polyline(new[] { cx, cy, ul[0], ul[1] }, false, ink, spokeW);
        yield return Polyline(new[] { cx, cy, b[0], b[1] }, false, ink, spokeW);
    }

    static IEnumerable<Prim> ArrowRight(double x1, double tipX, double y, InkKind ink)
    {
        yield return Ln(x1, y, tipX - 1.4, y, ink, 2.0);
        yield return Fill(new[] { tipX, y, tipX - 3.4, y - 2.2, tipX - 3.4, y + 2.2 }, ink);
    }

    static Prim[] Icon(int index) => index switch
    {
        0 => Status(),
        1 => Align(),
        2 => Grid(),
        3 => RhinoPush(),
        4 => GhPush(),
        5 => RhinoLive(),
        6 => GhLive(),
        7 => ListenOn(),
        8 => ListenOff(),
        _ => throw new ArgumentOutOfRangeException(nameof(index)),
    };

    static Prim[] Status() => new Prim[]
    {
        Stroke(12, 12, 8.3, InkKind.Fg),
        Dot(12, 8.4, 1.15, InkKind.Acc),
        Ln(12, 11.3, 12, 16.6, InkKind.Fg, 1.9),
    };

    static Prim[] Align() => new Prim[]
    {
        Stroke(12, 12, 5.4, InkKind.Fg),
        Ln(12, 2.0, 12, 5.3, InkKind.Fg),
        Ln(12, 18.7, 12, 22.0, InkKind.Fg),
        Ln(2.0, 12, 5.3, 12, InkKind.Fg),
        Ln(18.7, 12, 22.0, 12, InkKind.Fg),
        Dot(12, 12, 1.7, InkKind.Acc),
    };

    static Prim[] Grid() => new Prim[]
    {
        Rect(3.4, 3.4, 17.2, 17.2, InkKind.Fg, 1.7),
        Ln(9.1, 3.4, 9.1, 20.6, InkKind.Fg, 1.4),
        Ln(14.9, 3.4, 14.9, 20.6, InkKind.Fg, 1.4),
        Ln(3.4, 9.1, 20.6, 9.1, InkKind.Fg, 1.4),
        Ln(3.4, 14.9, 20.6, 14.9, InkKind.Fg, 1.4),
        Dot(9.1, 14.9, 2.0, InkKind.Acc),
    };

    static Prim[] RhinoPush()
    {
        var list = new List<Prim>();
        list.AddRange(Cube(7.1, 12, 4.4, 5.0, InkKind.Fg, 1.7, 1.3));
        list.AddRange(ArrowRight(13.2, 21.6, 12, InkKind.Acc));
        return list.ToArray();
    }

    static Prim[] GhPush()
    {
        var list = new List<Prim>();
        double[] xs = { 2.6, 8.2 };
        double[] ys = { 5.2, 10.8 };
        foreach (var y in ys)
            foreach (var x in xs)
                list.Add(Rect(x, y, 4.5, 4.5, InkKind.Fg, 1.7));
        list.AddRange(ArrowRight(13.6, 21.6, 12, InkKind.Acc));
        return list.ToArray();
    }

    static Prim[] RhinoLive()
    {
        var list = new List<Prim>();
        list.Add(Arc(12, 12, 8.6, -50, 290, InkKind.Acc, 1.9));
        list.Add(ArcHead(12, 12, 8.6, 240, +1, InkKind.Acc));
        list.AddRange(Cube(12, 12, 3.6, 4.1, InkKind.Fg, 1.6, 1.2));
        return list.ToArray();
    }

    static Prim[] GhLive()
    {
        var list = new List<Prim>();
        list.Add(Arc(12, 12, 8.6, -50, 290, InkKind.Acc, 1.9));
        list.Add(ArcHead(12, 12, 8.6, 240, +1, InkKind.Acc));
        double[] xs = { 8.7, 12.3 };
        double[] ys = { 8.7, 12.3 };
        foreach (var y in ys)
            foreach (var x in xs)
                list.Add(Rect(x, y, 3.0, 3.0, InkKind.Fg, 1.5));
        return list.ToArray();
    }

    static Prim[] ListenOn() => new Prim[]
    {
        Stroke(12, 12, 8.3, InkKind.Fg),
        Fill(new[] { 9.9, 8.1, 16.2, 12, 9.9, 15.9 }, InkKind.Acc),
    };

    static Prim[] ListenOff() => new Prim[]
    {
        Stroke(12, 12, 8.3, InkKind.Fg),
        Fill(new[] { 8.9, 8.9, 15.1, 8.9, 15.1, 15.1, 8.9, 15.1 }, InkKind.Acc),
    };

    // ------------------------------------------------------------------ SVG

    static string Svg(Prim[] prims, bool dark, bool flattenArcs = false)
    {
        var sb = new StringBuilder();
        sb.Append("<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"24\" height=\"24\" viewBox=\"0 0 24 24\" fill=\"none\">\n");
        foreach (var p in prims)
        {
            var ink = Hex(p.Ink, dark);
            switch (p)
            {
                case Poly pl:
                    sb.Append("  <path d=\"").Append(PathData(pl.Pts, pl.Closed)).Append("\" stroke=\"")
                        .Append(ink).Append("\" stroke-width=\"").Append(F(pl.Width))
                        .Append("\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/>\n");
                    break;
                case FillPoly fp:
                    sb.Append("  <path d=\"").Append(PathData(fp.Pts, true)).Append("\" fill=\"").Append(ink).Append("\"/>\n");
                    break;
                case Circ c:
                    if (c.Filled)
                        sb.Append("  <circle cx=\"").Append(F(c.Cx)).Append("\" cy=\"").Append(F(c.Cy))
                            .Append("\" r=\"").Append(F(c.R)).Append("\" fill=\"").Append(ink).Append("\"/>\n");
                    else
                        sb.Append("  <circle cx=\"").Append(F(c.Cx)).Append("\" cy=\"").Append(F(c.Cy))
                            .Append("\" r=\"").Append(F(c.R)).Append("\" stroke=\"").Append(ink)
                            .Append("\" stroke-width=\"").Append(F(c.Width)).Append("\"/>\n");
                    break;
                case ArcP a:
                    if (flattenArcs)
                    {
                        // SketchUp's SVG rasteriser is happiest with plain
                        // polylines; 48 segments on a 24px canvas is smooth.
                        var line = new List<double>();
                        const int steps = 48;
                        for (int i = 0; i <= steps; i++)
                        {
                            var ang = Rad(a.Start + a.Sweep * i / steps);
                            line.Add(a.Cx + a.R * Math.Cos(ang));
                            line.Add(a.Cy + a.R * Math.Sin(ang));
                        }
                        sb.Append("  <path d=\"").Append(PathData(line.ToArray(), false)).Append("\" stroke=\"").Append(ink)
                            .Append("\" stroke-width=\"").Append(F(a.Width))
                            .Append("\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/>\n");
                    }
                    else
                    {
                        sb.Append("  <path d=\"").Append(ArcData(a)).Append("\" stroke=\"").Append(ink)
                            .Append("\" stroke-width=\"").Append(F(a.Width))
                            .Append("\" stroke-linecap=\"round\"/>\n");
                    }
                    break;
            }
        }
        sb.Append("</svg>");
        return sb.ToString();
    }

    static string F(double v) => v.ToString("0.###", Inv);

    static string PathData(double[] pts, bool closed)
    {
        var sb = new StringBuilder();
        for (int i = 0; i + 1 < pts.Length; i += 2)
        {
            sb.Append(i == 0 ? 'M' : 'L');
            sb.Append(F(pts[i])).Append(' ').Append(F(pts[i + 1]));
            if (i + 2 < pts.Length) sb.Append(' ');
        }
        if (closed) sb.Append(" Z");
        return sb.ToString();
    }

    static string ArcData(ArcP a)
    {
        var s = Rad(a.Start);
        var e = Rad(a.Start + a.Sweep);
        var sx = a.Cx + a.R * Math.Cos(s);
        var sy = a.Cy + a.R * Math.Sin(s);
        var ex = a.Cx + a.R * Math.Cos(e);
        var ey = a.Cy + a.R * Math.Sin(e);
        var large = Math.Abs(a.Sweep) > 180 ? 1 : 0;
        var sweepFlag = a.Sweep >= 0 ? 1 : 0;
        return $"M{F(sx)} {F(sy)} A{F(a.R)} {F(a.R)} 0 {large} {sweepFlag} {F(ex)} {F(ey)}";
    }

    static string Hex(InkKind k, bool dark) => k switch
    {
        InkKind.Fg => dark ? "#ECECEC" : "#383E47",
        _ => dark ? "#7FB2FF" : "#3B78E7",
    };

    // ------------------------------------------------------------------ raster

    static Color Rgb(InkKind k, bool dark) => ColorTranslator.FromHtml(Hex(k, dark));

    static void DrawIcon(Graphics g, Prim[] prims, double scale, bool dark)
    {
        foreach (var p in prims)
        {
            var col = Rgb(p.Ink, dark);
            switch (p)
            {
                case Poly pl:
                    using (var pen = new Pen(col, (float)(pl.Width * scale)) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round })
                        g.DrawLines(pen, Scaled(pl.Pts, scale, pl.Closed));
                    break;
                case FillPoly fp:
                    using (var brush = new SolidBrush(col))
                        g.FillPolygon(brush, Scaled(fp.Pts, scale, true));
                    break;
                case Circ c:
                    var rect = new RectangleF((float)((c.Cx - c.R) * scale), (float)((c.Cy - c.R) * scale),
                        (float)(2 * c.R * scale), (float)(2 * c.R * scale));
                    if (c.Filled)
                    {
                        using var brush = new SolidBrush(col);
                        g.FillEllipse(brush, rect);
                    }
                    else
                    {
                        using var pen = new Pen(col, (float)(c.Width * scale));
                        g.DrawEllipse(pen, rect);
                    }
                    break;
                case ArcP a:
                    var pts = new List<PointF>();
                    const int steps = 96;
                    for (int i = 0; i <= steps; i++)
                    {
                        var ang = Rad(a.Start + a.Sweep * i / steps);
                        pts.Add(new PointF((float)((a.Cx + a.R * Math.Cos(ang)) * scale),
                            (float)((a.Cy + a.R * Math.Sin(ang)) * scale)));
                    }
                    using (var pen = new Pen(col, (float)(a.Width * scale)) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round })
                        g.DrawLines(pen, pts.ToArray());
                    break;
            }
        }
    }

    static PointF[] Scaled(double[] pts, double scale, bool close)
    {
        var n = pts.Length / 2;
        var arr = new PointF[close ? n + 1 : n];
        for (int i = 0; i < n; i++)
            arr[i] = new PointF((float)(pts[i * 2] * scale), (float)(pts[i * 2 + 1] * scale));
        if (close) arr[n] = arr[0];
        return arr;
    }

    static Bitmap RenderIcon(int size, int index, bool dark)
    {
        const int super = 8;
        var big = new Bitmap(size * super, size * super, PixelFormat.Format32bppArgb);
        using (var g = Graphics.FromImage(big))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.Clear(Color.Transparent);
            DrawIcon(g, Icon(index), size * super / 24.0, dark);
        }

        var small = new Bitmap(size, size, PixelFormat.Format32bppArgb);
        using (var g = Graphics.FromImage(small))
        {
            g.Clear(Color.Transparent);
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.CompositingMode = CompositingMode.SourceCopy;
            g.DrawImage(big, new Rectangle(0, 0, size, size), 0, 0, big.Width, big.Height, GraphicsUnit.Pixel);
        }
        big.Dispose();
        return small;
    }

    static byte[] StripPng(int size)
    {
        using var strip = new Bitmap(size, size * Buttons.Length, PixelFormat.Format32bppArgb);
        using (var g = Graphics.FromImage(strip))
        {
            g.Clear(Color.Transparent);
            for (int i = 0; i < Buttons.Length; i++)
            {
                using var icon = RenderIcon(size, i, dark: false);
                g.DrawImage(icon, new Rectangle(0, i * size, size, size));
            }
        }
        using var ms = new MemoryStream();
        strip.Save(ms, ImageFormat.Png);
        return ms.ToArray();
    }

    // ------------------------------------------------------------------ SketchUp icons

    // One light-theme SVG per toolbar button, named after the icon key
    // (status.svg, align.svg, ...) so gh_sync_su/toolbar.rb can pick them up.
    static void WriteSuIcons(string dir)
    {
        Directory.CreateDirectory(dir);
        for (int i = 0; i < Buttons.Length; i++)
        {
            var path = Path.Combine(dir, Buttons[i].Icon + ".svg");
            File.WriteAllText(path, Svg(Icon(i), dark: false, flattenArcs: true), new UTF8Encoding(false));
            Console.WriteLine("wrote " + Path.GetFullPath(path));
        }
    }

    static void WritePreview(string path)
    {
        const int cell = 72;
        int rows = (Buttons.Length + 3) / 4;
        using var bmp = new Bitmap(cell * 4, cell * rows * 2, PixelFormat.Format32bppArgb);
        using (var g = Graphics.FromImage(bmp))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.Clear(ColorTranslator.FromHtml("#F3F4F6"));
            using (var dark = new SolidBrush(ColorTranslator.FromHtml("#26282C")))
                g.FillRectangle(dark, 0, cell * rows, cell * 4, cell * rows);
            for (int i = 0; i < Buttons.Length; i++)
            {
                int c = i % 4, r = i / 4;
                g.TranslateTransform(c * cell, r * cell);
                DrawIcon(g, Icon(i), cell / 24.0, dark: false);
                g.TranslateTransform(-c * cell, -r * cell);

                g.TranslateTransform(c * cell, (r + rows) * cell);
                DrawIcon(g, Icon(i), cell / 24.0, dark: true);
                g.TranslateTransform(-c * cell, -(r + rows) * cell);
            }
        }
        bmp.Save(path, ImageFormat.Png);
    }

    // ------------------------------------------------------------------ RUI

    static string Esc(string s) => s.Replace("&", "&amp;").Replace("<", "&lt;").Replace(">", "&gt;");

    static string Loc(string tag, string en, string zh)
        => $"<{tag}><locale_1033>{Esc(en)}</locale_1033><locale_2052>{Esc(zh)}</locale_2052></{tag}>";

    static string BuildRui()
    {
        var sb = new StringBuilder();
        sb.Append("<?xml version=\"1.0\" encoding=\"utf-8\"?>\n");
        sb.Append($"<RhinoUI major_ver=\"5\" minor_ver=\"0\" guid=\"{RuiGuid}\" plug_in_guid=\"{PluginGuid}\" localize=\"False\" default_language_id=\"1033\" dpi_scale=\"100\">\n");

        sb.Append("  <extend_rhino_menus>\n");
        sb.Append($"    <menu guid=\"{MenuGuid}\">\n");
        sb.Append("      <text>\n        <locale_1033>GhSuLink</locale_1033>\n        <locale_2052>GhSuLink</locale_2052>\n      </text>\n");
        sb.Append("    </menu>\n");
        sb.Append("  </extend_rhino_menus>\n");
        sb.Append("  <menus />\n");

        sb.Append("  <tool_bar_groups>\n");
        sb.Append($"    <tool_bar_group guid=\"{GroupGuid}\" dock_bar_guid64=\"{DockGuid64}\" active_tool_bar_group=\"{GroupItemGuid}\" single_file=\"False\" hide_single_tab=\"False\" point_floating=\"300,200\">\n");
        sb.Append("      <text>\n        <locale_1033>GhSuLink</locale_1033>\n        <locale_2052>GhSuLink</locale_2052>\n      </text>\n");
        sb.Append($"      <tool_bar_group_item guid=\"{GroupItemGuid}\" major_version=\"1\" minor_version=\"1\">\n");
        sb.Append("        <text>\n          <locale_1033>GhSuLink</locale_1033>\n          <locale_2052>GhSuLink</locale_2052>\n        </text>\n");
        sb.Append($"        <tool_bar_id>{ToolbarGuid}</tool_bar_id>\n");
        sb.Append("      </tool_bar_group_item>\n");
        sb.Append("      <dock_bar_info dpi_scale=\"100\" dock_bar=\"False\" docking=\"True\" horz=\"False\" visible=\"True\" floating=\"True\" mru_float_style=\"8192\" bar_id=\"59480\" mru_width=\"360\" point_pos=\"-1,-1\" float_point=\"300,200\" rect_mru_dock_pos=\"0,0,360,43\" dock_location_u=\"59420\" dock_location=\"top\" float_size=\"360,43\" />\n");
        sb.Append("    </tool_bar_group>\n");
        sb.Append("  </tool_bar_groups>\n");

        sb.Append("  <tool_bars>\n");
        sb.Append($"    <tool_bar guid=\"{ToolbarGuid}\">\n");
        sb.Append("      <text>\n        <locale_1033>GhSuLink</locale_1033>\n        <locale_2052>GhSuLink</locale_2052>\n      </text>\n");
        for (int i = 0; i < Buttons.Length; i++)
        {
            sb.Append($"      <tool_bar_item guid=\"{ItemGuids[i]}\" display_style_from_parent=\"False\">\n");
            sb.Append($"        <left_macro_id>{MacroGuids[i]}</left_macro_id>\n");
            sb.Append("      </tool_bar_item>\n");
        }
        sb.Append("    </tool_bar>\n");
        sb.Append("  </tool_bars>\n");

        sb.Append("  <macros>\n");
        for (int i = 0; i < Buttons.Length; i++)
        {
            var b = Buttons[i];
            sb.Append($"    <macro_item guid=\"{MacroGuids[i]}\" bitmap_id=\"{IconGuids[i]}\">\n");
            sb.Append("      ").Append(Loc("text", b.En, b.Zh)).Append('\n');
            sb.Append("      ").Append(Loc("tooltip", b.EnTip, b.ZhTip)).Append('\n');
            sb.Append("      ").Append(Loc("button_text", b.En, b.Zh)).Append('\n');
            sb.Append($"      <script>{Esc(b.Script)}</script>\n");
            sb.Append("    </macro_item>\n");
        }
        sb.Append("  </macros>\n");

        sb.Append("  <icons>\n");
        for (int i = 0; i < Buttons.Length; i++)
        {
            var light = Svg(Icon(i), dark: false);
            var dark = Svg(Icon(i), dark: true);
            sb.Append($"    <icon guid=\"{IconGuids[i]}\" name=\"{IconGuids[i]}.svg\">\n");
            sb.Append("      <light>").Append(light).Append("</light>\n");
            sb.Append("      <dark>").Append(dark).Append("</dark>\n");
            sb.Append("    </icon>\n");
        }
        sb.Append("  </icons>\n");

        sb.Append("  <bitmaps>\n");
        AppendBitmap(sb, "small_bitmap", 16);
        AppendBitmap(sb, "normal_bitmap", 24);
        AppendBitmap(sb, "large_bitmap", 32);
        sb.Append("  </bitmaps>\n");

        sb.Append("  <scripts />\n");
        sb.Append("</RhinoUI>\n");
        return sb.ToString();
    }

    static void AppendBitmap(StringBuilder sb, string tag, int size)
    {
        sb.Append($"    <{tag} item_width=\"{size}\" item_height=\"{size}\">\n");
        for (int i = 0; i < Buttons.Length; i++)
            sb.Append($"      <bitmap_item guid=\"{IconGuids[i]}\" index=\"{i}\" />\n");
        sb.Append("      <bitmap>").Append(Convert.ToBase64String(StripPng(size))).Append("</bitmap>\n");
        sb.Append($"    </{tag}>\n");
    }
}
