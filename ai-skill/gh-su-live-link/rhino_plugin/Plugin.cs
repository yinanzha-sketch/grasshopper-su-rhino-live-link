using Rhino.PlugIns;

namespace GhSuLink;

/// <summary>
/// Grasshopper &lt;-&gt; SketchUp live link.
///
/// Loading the .rhp is the whole setup: the SketchUp side is already running
/// its own watcher, this side just has to be there to receive and to push.
/// </summary>
[System.Runtime.InteropServices.Guid("9C4E1A2B-7D3F-4B58-8E61-A2C5F0D93B47")]
public class GhSuLinkPlugin : PlugIn
{
    public static GhSuLinkPlugin Instance { get; private set; }

    public GhSuLinkPlugin()
    {
        Instance = this;
    }

    public override PlugInLoadTime LoadTime => PlugInLoadTime.AtStartup;

    protected override LoadReturnCode OnLoad(ref string errorMessage)
    {
        try
        {
            LinkRuntime.Initialize();
            return LoadReturnCode.Success;
        }
        catch (Exception ex)
        {
            // A broken link must not throw a modal dialog on every Rhino start;
            // the log is enough and the commands can be retried by hand.
            errorMessage = ex.Message;
            try
            {
                LinkRuntime.Log("OnLoad failed: " + ex);
            }
            catch
            {
            }
            Rhino.RhinoApp.WriteLine("GhSuLink: load failed - " + ex.Message);
            return LoadReturnCode.Success;
        }
    }
}
