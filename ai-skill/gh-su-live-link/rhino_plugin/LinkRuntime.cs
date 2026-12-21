using System.Reflection;
using System.Text;
using Rhino;

namespace GhSuLink;

/// <summary>
/// Owns the two directions of the link and the embedded Python workers that
/// implement them.
///
/// The Python files are shipped inside the .rhp and unpacked to
/// %APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink on every load, so the plug-in
/// works no matter where (or whether) the source project folder still exists.
/// </summary>
internal static class LinkRuntime
{
    public const string SuToGhSlot = "su_to_gh";
    public const string GhToSuSlot = "gh_su_live";

    static readonly string[] Scripts =
    {
        "su_to_gh.py",
        "gh_su_live.py",
        "gh_push_selected.py",
        "rhino_to_su.py",
    };

    static System.Windows.Forms.Timer _starter;
    static int _attempts;

    public static string ScriptDir { get; private set; }
    public static string LogPath { get; private set; }
    static string PyDir => ScriptDir.Replace('\\', '/');

    public static void Initialize()
    {
        var appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
        ScriptDir = Path.Combine(appData, "McNeel", "Rhinoceros", "8.0", "GhSuLink");
        LogPath = Path.Combine(ScriptDir, "ghsulink.log");

        Directory.CreateDirectory(ScriptDir);
        ExtractScripts();
        Log("plugin loaded from " + Assembly.GetExecutingAssembly().Location);

        // OnLoad runs while Rhino is still building its document, and the
        // Python engine wants a live command line, so give the app a moment
        // to settle before touching it.
        _starter = new System.Windows.Forms.Timer { Interval = 1500 };
        _starter.Tick += OnStarterTick;
        _starter.Start();
    }

    static void OnStarterTick(object sender, EventArgs e)
    {
        var timer = _starter;
        _starter = null;
        timer?.Stop();
        timer?.Dispose();
        _starter = null;

        try
        {
            var output = Run(BootstrapCode());
            Log("autostart: " + output);
            Echo(output);
        }
        catch (Exception ex)
        {
            // The IronPython plug-in may still be coming up when we fire, so
            // keep trying for a few seconds before giving up.
            _attempts++;
            if (_attempts < 12)
            {
                Log("autostart retry " + _attempts + ": " + ex.Message);
                StartStarter();
                return;
            }

            Log("autostart failed: " + ex);
            RhinoApp.WriteLine("GhSuLink: SketchUp -> Rhino listener did not start (" + ex.Message + ")");
            RhinoApp.WriteLine("GhSuLink: see " + LogPath);
        }
    }

    static void StartStarter()
    {
        _starter = new System.Windows.Forms.Timer { Interval = 1000 };
        _starter.Tick += OnStarterTick;
        _starter.Start();
    }

    // ------------------------------------------------------------------ #
    // script plumbing
    // ------------------------------------------------------------------ #

    static void ExtractScripts()
    {
        var asm = Assembly.GetExecutingAssembly();
        var resources = asm.GetManifestResourceNames();

        foreach (var script in Scripts)
        {
            var name = Array.Find(resources, n =>
                n.EndsWith("." + script, StringComparison.Ordinal));
            if (name == null)
            {
                Log("missing embedded resource for " + script);
                continue;
            }

            string text;
            using (var stream = asm.GetManifestResourceStream(name))
            using (var reader = new StreamReader(stream, Encoding.UTF8, true))
            {
                text = reader.ReadToEnd();
            }

            var target = Path.Combine(ScriptDir, script);
            try
            {
                if (File.Exists(target) &&
                    File.ReadAllText(target, Encoding.UTF8) == text)
                {
                    continue;
                }
                File.WriteAllText(target, text, new UTF8Encoding(false));
                Log("unpacked " + script + " (" + text.Length + " chars)");
            }
            catch (Exception ex)
            {
                Log("could not write " + script + ": " + ex.Message);
            }
        }
    }

    /// <summary>Run a Python snippet and return whatever it printed.</summary>
    public static string Run(string code)
    {
        var py = Rhino.Runtime.PythonScript.Create();
        if (py == null)
        {
            throw new InvalidOperationException("IronPython is not loaded yet");
        }

        var buffer = new StringBuilder();
        CaptureOutput(py, buffer);
        py.ExecuteScript(code);
        return buffer.ToString();
    }

    /// <summary>
    /// PythonScript.Output is an Action&lt;string&gt; sink rather than a string.
    /// It is wired up by reflection so a signature change in a future Rhino
    /// downgrades to "no captured output" instead of a load failure.
    /// </summary>
    static void CaptureOutput(object py, StringBuilder buffer)
    {
        var handler = new Action<string>(s => buffer.Append(s));
        var type = py.GetType();

        var prop = type.GetProperty("Output");
        if (prop != null && prop.CanWrite && prop.PropertyType == typeof(Action<string>))
        {
            prop.SetValue(py, handler);
            return;
        }

        var field = type.GetField("Output");
        if (field != null && field.FieldType == typeof(Action<string>))
        {
            field.SetValue(py, handler);
        }
    }

    public static string RunSnippet(string code)
    {
        try
        {
            var output = Run(code);
            return string.IsNullOrWhiteSpace(output) ? "(no output)" : output.TrimEnd();
        }
        catch (Exception ex)
        {
            Log("snippet failed: " + ex);
            return "failed: " + ex.Message;
        }
    }

    static void Echo(string text)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            return;
        }
        foreach (var line in text.Replace("\r", string.Empty).Split('\n'))
        {
            if (line.Length > 0)
            {
                RhinoApp.WriteLine("GhSuLink: " + line);
            }
        }
    }

    public static void Log(string message)
    {
        try
        {
            File.AppendAllText(LogPath,
                DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  " + message + Environment.NewLine,
                Encoding.UTF8);
        }
        catch
        {
            // Logging must never be the reason the link fails.
        }
    }

    // ------------------------------------------------------------------ #
    // snippets
    // ------------------------------------------------------------------ #

    static string BootstrapCode()
    {
        const string code = @"
import codecs
path = '__DIR__/su_to_gh.py'
ns = {'__name__': 'ghsulink_su_to_gh', '__file__': path}
exec compile(codecs.open(path, 'r', 'utf-8').read(), path, 'exec') in ns
print('SU->GH listening  ' + str(ns['summary']()))
";
        return code.Replace("__DIR__", PyDir);
    }

    public static string StatusCode()
    {
        const string code = @"
import System
slot = System.AppDomain.CurrentDomain.GetData('su_to_gh')
if slot is None or not slot.get('ns'):
    print('SU->GH : off          (SuLinkOn starts it)')
else:
    ns = slot['ns']
    print('SU->GH : ' + str(ns['summary']()))
    print('         ' + str(ns['align_status']()).replace('\n', '\n         '))

slot = System.AppDomain.CurrentDomain.GetData('gh_su_live')
if slot is None or not slot.get('ns'):
    print('GH->SU : live off     (SuLinkLive toggles, SuLinkPush is one shot)')
else:
    print('GH->SU : ' + str(slot['ns']['summary']()))

slot = System.AppDomain.CurrentDomain.GetData('rhino_to_su')
if slot is None or not slot.get('ns'):
    print('RH->SU : idle         (SuLinkRhino pushes selected Rhino objects)')
else:
    print('RH->SU : ' + str(slot['ns']['summary']()))
slot = System.AppDomain.CurrentDomain.GetData('rhino_to_su_live')
if slot is not None and slot.get('ns'):
    print('         ' + str(slot['ns']['live_summary']()))
else:
    print('         live off (SuLinkRhinoLive toggles)')
print('scripts: __DIR__')
";
        return code.Replace("__DIR__", PyDir);
    }

    public static string RhinoCode()
    {
        const string code = @"
import codecs
path = '__DIR__/rhino_to_su.py'
ns = {'__name__': 'ghsulink_rhino_to_su', '__file__': path}
exec compile(codecs.open(path, 'r', 'utf-8').read(), path, 'exec') in ns
";
        return code.Replace("__DIR__", PyDir);
    }

    public static string RhinoLiveCode()
    {
        const string code = @"
import codecs, System
slot = System.AppDomain.CurrentDomain.GetData('rhino_to_su_live')
if slot is not None and slot.get('ns'):
    print('RH->SU ' + str(slot['ns']['unregister_live']()))
else:
    path = '__DIR__/rhino_to_su.py'
    ns = {'__name__': 'ghsulink_rhino_live', '__file__': path,
          'RHINO_TO_SU_AUTORUN': False}
    exec compile(codecs.open(path, 'r', 'utf-8').read(), path, 'exec') in ns
    print('RH->SU ' + str(ns['register_live']()))
";
        return code.Replace("__DIR__", PyDir);
    }

    public static string OnCode()
    {
        const string code = @"
import codecs, System
slot = System.AppDomain.CurrentDomain.GetData('su_to_gh')
if slot is not None and slot.get('ns'):
    print('SU->GH already running  ' + str(slot['ns']['summary']()))
else:
    path = '__DIR__/su_to_gh.py'
    # Starting the listener by hand should still import a push that arrived
    # while it was off; only the automatic start on Rhino launch ignores the
    # payload file left behind by the previous session.
    ns = {'__name__': 'ghsulink_su_to_gh', '__file__': path,
          'SU_TO_GH_REPLAY_PENDING': True}
    exec compile(codecs.open(path, 'r', 'utf-8').read(), path, 'exec') in ns
    print('SU->GH started  ' + str(ns['summary']()))
";
        return code.Replace("__DIR__", PyDir);
    }

    public static string OffCode()
    {
        const string code = @"
import System
slot = System.AppDomain.CurrentDomain.GetData('su_to_gh')
if slot is None or not slot.get('ns'):
    print('SU->GH already off')
else:
    print('SU->GH ' + str(slot['ns']['unregister']()))
";
        return code;
    }

    public static string PushCode()
    {
        const string code = @"
import codecs
path = '__DIR__/gh_push_selected.py'
ns = {'__name__': 'ghsulink_push', '__file__': path}
exec compile(codecs.open(path, 'r', 'utf-8').read(), path, 'exec') in ns
";
        return code.Replace("__DIR__", PyDir);
    }

    public static string LiveCode()
    {
        const string code = @"
import codecs, System
slot = System.AppDomain.CurrentDomain.GetData('gh_su_live')
if slot is not None and slot.get('ns'):
    slot['ns']['_detach']()
    print('GH->SU live: stopped')
else:
    path = '__DIR__/gh_su_live.py'
    ns = {'__name__': 'ghsulink_live', '__file__': path, 'GH_SU_AUTORUN': False}
    exec compile(codecs.open(path, 'r', 'utf-8').read(), path, 'exec') in ns
    original = ns['write_once']
    ns['write_once'] = lambda *a, **k: None
    try:
        ns['register']()
    finally:
        ns['write_once'] = original
    print('GH->SU live: on (no initial push; the next solve writes it)')
";
        return code.Replace("__DIR__", PyDir);
    }

    public static string ClearCode()
    {
        const string code = @"
import System
slot = System.AppDomain.CurrentDomain.GetData('su_to_gh')
if slot is None or not slot.get('ns'):
    import Rhino
    doc = Rhino.RhinoDoc.ActiveDoc
    n = 0
    if doc is not None:
        layer = doc.Layers.Find('SU_Selection', True)
        if layer >= 0:
            objects = doc.Objects.FindByLayer('SU_Selection')
            if objects is not None:
                for ob in objects:
                    if doc.Objects.Delete(ob, True):
                        n += 1
            doc.Views.Redraw()
    print('SU->Rhino cleared %d objects from layer SU_Selection' % n)
else:
    print('SU->Rhino ' + str(slot['ns']['clear_pushed']()))
";
        return code;
    }

    public static string AlignCode()
    {
        const string code = @"
import System
slot = System.AppDomain.CurrentDomain.GetData('su_to_gh')
if slot is None or not slot.get('ns'):
    print('SU->GH is off - run SuLinkOn first')
else:
    ns = slot['ns']
    print(ns['doctor']())
    print('')
    print(ns['align_status']())
    print('')
    print(ns['grid_status']())
";
        return code;
    }

    public static string GridCode()
    {
        const string code = @"
import codecs, System
slot = System.AppDomain.CurrentDomain.GetData('su_to_gh')
if slot is not None and slot.get('ns'):
    ns = slot['ns']
    ns['grid_align'](True)
else:
    path = '__DIR__/su_to_gh.py'
    ns = {'__name__': 'ghsulink_grid', '__file__': path, 'SU_TO_GH_AUTORUN': False}
    exec compile(codecs.open(path, 'r', 'utf-8').read(), path, 'exec') in ns
    ns['grid_align'](True)
";
        return code.Replace("__DIR__", PyDir);
    }
}
