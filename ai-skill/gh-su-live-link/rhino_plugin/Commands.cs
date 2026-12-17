using Rhino;
using Rhino.Commands;

namespace GhSuLink;

/// <summary>Text output goes to the command line; every command is a no-op
/// unless the link is in the state it expects.</summary>
static class Cmd
{
    public static Result Emit(string code)
    {
        RhinoApp.WriteLine(LinkRuntime.RunSnippet(code));
        return Result.Success;
    }
}

public class SuLinkStatusCommand : Command
{
    public override string EnglishName => "SuLinkStatus";

    protected override Result RunCommand(RhinoDoc doc, RunMode mode)
    {
        RhinoApp.WriteLine("GhSuLink - Grasshopper <-> SketchUp");
        RhinoApp.WriteLine("  SuLinkStatus  this report");
        RhinoApp.WriteLine("  SuLinkOn/Off  start or stop SketchUp -> Rhino");
        RhinoApp.WriteLine("  SuLinkPush    push the selected GH components to SketchUp");
        RhinoApp.WriteLine("  SuLinkLive    toggle auto push on every GH solve");
        RhinoApp.WriteLine("  SuLinkRhino   push the selected Rhino objects to SketchUp");
        RhinoApp.WriteLine("  SuLinkRhinoLive  toggle auto push on Rhino selection change");
        RhinoApp.WriteLine("  SuLinkAlign   check the SU/Rhino coordinate calibration");
        return Cmd.Emit(LinkRuntime.StatusCode());
    }
}

public class SuLinkOnCommand : Command
{
    public override string EnglishName => "SuLinkOn";

    protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        => Cmd.Emit(LinkRuntime.OnCode());
}

public class SuLinkOffCommand : Command
{
    public override string EnglishName => "SuLinkOff";

    protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        => Cmd.Emit(LinkRuntime.OffCode());
}

public class SuLinkPushCommand : Command
{
    public override string EnglishName => "SuLinkPush";

    protected override Result RunCommand(RhinoDoc doc, RunMode mode)
    {
        RhinoApp.WriteLine("GhSuLink: pushing the highlighted Grasshopper components...");
        return Cmd.Emit(LinkRuntime.PushCode());
    }
}

public class SuLinkLiveCommand : Command
{
    public override string EnglishName => "SuLinkLive";

    protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        => Cmd.Emit(LinkRuntime.LiveCode());
}

public class SuLinkAlignCommand : Command
{
    public override string EnglishName => "SuLinkAlign";

    protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        => Cmd.Emit(LinkRuntime.AlignCode());
}

public class SuLinkRhinoCommand : Command
{
    public override string EnglishName => "SuLinkRhino";

    protected override Result RunCommand(RhinoDoc doc, RunMode mode)
    {
        RhinoApp.WriteLine("GhSuLink: pushing the selected Rhino objects...");
        return Cmd.Emit(LinkRuntime.RhinoCode());
    }
}

public class SuLinkRhinoLiveCommand : Command
{
    public override string EnglishName => "SuLinkRhinoLive";

    protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        => Cmd.Emit(LinkRuntime.RhinoLiveCode());
}
