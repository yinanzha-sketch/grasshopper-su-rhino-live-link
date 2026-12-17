# Rhino 侧插件 GhSuLink

Rhino 8 插件（`.rhp`）。启动时自动把 SketchUp → Rhino 的监听挂上，并提供八个命令。
Python 逻辑内嵌在 `.rhp` 里，加载时解包到 `%APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink\`，
所以插件不依赖本项目目录是否存在。

## 文件

| 文件 | 作用 |
|---|---|
| `dist/GhSuLink.rhp` | 成品，可直接安装 |
| `install.bat` | 拷到 `%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\` |
| `uninstall.bat` | 从插件目录删除（解包的 python 脚本保留） |
| `Plugin.cs` | `PlugIn` 子类，`LoadTime = AtStartup` |
| `LinkRuntime.cs` | 解包内嵌脚本、定时器、Python 调用、日志 |
| `Commands.cs` | 八个命令的定义 |
| `GhSuLink.csproj` | 编译配置（`net7.0-windows`，`TargetExt=.rhp`） |
| `global.json` | 锁定 .NET SDK 8.0.204 |

## 编译

```bash
dotnet build GhSuLink.csproj -c Release
# 输出 artifacts/Release/net7.0-windows/GhSuLink.rhp
```

依赖本机 `C:\Program Files\Rhino 8` 里的 `RhinoCommon.dll` 和 `Grasshopper.dll`（csproj 里的
`RhinoInstallDir`）。Rhino 装在别处就改这一项。

> csproj 通过 `..\bridge\*.py` 把四个脚本内嵌成 `EmbeddedResource`。
> **改了那些 py 必须重新 build**，否则插件里跑的还是旧版本。

## 命令

| 命令 | 作用 |
|---|---|
| `SuLinkStatus` | 三个方向的实时状态 + 坐标校准摘要 |
| `SuLinkPush` | 把 GH 画布上选中的电池推去 SketchUp |
| `SuLinkLive` | 开关「每次 GH 求解自动推全量」，默认关 |
| `SuLinkRhino` | 把 Rhino 里选中的物体推去 SketchUp，一次性 |
| `SuLinkRhinoLive` | 开关「Rhino 选区变化时自动推」，默认关 |
| `SuLinkAlign` | 坐标诊断（`doctor()`），判断偏移是否过期 |
| `SuLinkOn` / `SuLinkOff` | 手动起停 SU → Rhino 监听 |

## 启动行为

1. `OnLoad`：解包内嵌 py → `%APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink\`
2. 1.5 秒后：执行 `su_to_gh.py`，SU → Rhino 监听常驻
3. IronPython 还没就绪就每 1 秒重试，最多 12 次
4. 之后静默，只等 SketchUp 推选区过来

## 排错

日志：`%APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink\ghsulink.log`
加载失败只写日志、不弹窗（避免每次开机都弹）。

## 注意

- `Plugin.cs` 里的 `[Guid("9C4E1A2B-...")]` **不能随便改**，改了 Rhino 会当新插件重新注册。
- 目标框架是 `net7.0-windows`，与 Rhino 8 的运行时匹配；升到 Rhino 9 需要重新确认。
