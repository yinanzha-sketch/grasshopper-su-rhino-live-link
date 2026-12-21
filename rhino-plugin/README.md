# Rhino 侧插件 GhSuLink

Rhino 8 插件（`.rhp`）。启动时自动把 SketchUp → Rhino 的监听挂上，提供八个命令和一条
带图标的工具栏。Python 逻辑内嵌在 `.rhp` 里，加载时解包到
`%APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink\`，所以插件不依赖本项目目录是否存在。

## 文件

| 文件 | 作用 |
|---|---|
| `dist/GhSuLink.rhp` | 成品，可直接安装 |
| `dist/GhSuLink.deps.json` / `.runtimeconfig.json` | net8 运行时清单 |
| `dist/GhSuLink.rui` | 工具栏定义（9 个带图标按钮，含 light/dark SVG 与 PNG 位图条） |
| `install.bat` | 拷到 `Plug-ins\` **并写 HKCU 注册项** + 注册 `RuiFile` |
| `uninstall.bat` | 删除上述文件与注册项 |
| `tools/IconGen/` | 图标与 RUI 生成器（不参与主工程编译；`--su-icons <dir>` 同时导出 SketchUp 工具栏用的 24px SVG） |
| `Plugin.cs` | `PlugIn` 子类，`LoadTime = AtStartup` |
| `LinkRuntime.cs` | 解包内嵌脚本、定时器、Python 调用、日志 |
| `../bridge/su_to_gh.py` | SU → Rhino：组 → Rhino 组、组件 → 块定义 + 块实例（内嵌进 `.rhp`） |
| `../bridge/rhino_to_su.py` | Rhino → SU：块定义/实例 → SU 组件、组 → SU 组（内嵌进 `.rhp`） |
| `Commands.cs` | 八个命令的定义 |
| `GhSuLink.csproj` | 编译配置（`net8.0-windows`，`TargetExt=.rhp`） |
| `global.json` | 锁定 .NET SDK 8.0.204 |

## 编译

```bash
dotnet build GhSuLink.csproj -c Release
# 输出 artifacts/Release/net8.0-windows/GhSuLink.rhp
```

依赖本机 `C:\Program Files\Rhino 8` 里的 `System\netcore\RhinoCommon.dll`
（csproj 里的 `RhinoInstallDir`）。Rhino 装在别处就改这一项。

> Rhino 8.35 实际跑在 .NET 8 上（8.20–8.35 默认 .NET Core 8），所以插件目标框架是
> `net8.0-windows`，引用的也是 `netcore` 版 RhinoCommon。别再用 `System\RhinoCommon.dll`
> （那是 .NET Framework 版）。

> csproj 通过 `..\bridge\*.py` 把四个脚本内嵌成 `EmbeddedResource`。
> **改了那些 py 必须重新 build**，否则插件里跑的还是旧版本。

## 安装（重要：必须注册）

只把 `.rhp` 拷进 `%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\` **Rhino 不会加载它**；
Rhino 要求插件在 `HKCU\Software\McNeel\Rhinoceros\8.0\Plug-Ins\<插件 GUID>` 下有注册项。
现在的 `install.bat` 会同时做三件事：

1. 关掉 Rhino 8 后双击 `install.bat`：
   - 拷贝 `GhSuLink.rhp`、`deps.json`、`runtimeconfig.json`、`GhSuLink.rui` 到 `Plug-ins\`
   - 写入插件 GUID `9c4e1a2b-7d3f-4b58-8e61-a2c5f0d93b47` 的注册项（`LoadMode=1`、`RuiFile` 指向 RUI）
2. 启动 Rhino 8
3. 命令行输入 `SuLinkStatus` 验证；工具栏上应出现 `GhSuLink`（9 个图标按钮）

如果之前只拷过文件没注册，Rhino 里既没有命令也没有解包目录
（`%APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink\` 不存在）——重新跑一遍新版 `install.bat` 再启动即可。

## 工具栏

工具栏 `GhSuLink` 由 `dist/GhSuLink.rui` 定义，9 个按钮从左到右：

| 图标含义 | 宏文字 | 执行命令 |
|---|---|---|
| 状态（i 圆标） | 状态 | `_SuLinkStatus` |
| 校准（靶心） | 校准 | `_SuLinkAlign` |
| 网格 + 点 | 轴网对位 | `_SuLinkGrid` |
| 立方体 → 箭头 | Rhino → SU | `_SuLinkRhino` |
| 网格 → 箭头 | GH → SU | `_SuLinkPush` |
| 循环箭头 + 立方体 | Rhino 自动 | `_SuLinkRhinoLive` |
| 循环箭头 + 网格 | GH 自动 | `_SuLinkLive` |
| 播放圆标 | 监听 开 | `_SuLinkOn` |
| 停止圆标 | 监听 关 | `_SuLinkOff` |

- 图标同时带 SVG（`<icons>` light/dark）与 PNG 条带（16/24/32，`<bitmaps>`），深浅主题都能看。
- 改图标/文案/按钮顺序：改 `tools/IconGen/Program.cs` 里的 `Buttons` 或图标函数，然后
  `dotnet run --project tools/IconGen -- dist/GhSuLink.rui [preview.png]` 重新生成，
  重新跑 `install.bat`（或把新 `GhSuLink.rui` 拷到 `Plug-ins\`）。
- SketchUp 侧 `gh_sync_su/toolbar.rb` 用的是同一套图标：在上面命令末尾加
  `--su-icons "..\sketchup-plugin\gh_sync_su\icons"`，会按 `status / align / grid / rhino_push /
  gh_push / rhino_live / gh_live / listen_on / listen_off` 输出 9 个 24px SVG（浅色主题、
  圆弧折成折线以适配 SketchUp 的 SVG 光栅器）。
- RUI 里所有 GUID 是固定的，不要随便换；换掉后 Rhino 会把工具栏当新的。

## 命令

| 命令 | 作用 |
|---|---|
| `SuLinkStatus` | 三个方向的实时状态 + 坐标校准摘要 |
| `SuLinkPush` | 把 GH 画布上选中的电池推去 SketchUp |
| `SuLinkLive` | 开关「每次 GH 求解自动推全量」，默认关 |
| `SuLinkRhino` | 把 Rhino 里选中的物体推去 SketchUp，一次性 |
| `SuLinkRhinoLive` | 开关「Rhino 选区变化时自动推」，默认关 |
| `SuLinkAlign` | 坐标诊断（`doctor()`），判断偏移是否过期；并显示最近一次轴网对位结果 |
| `SuLinkGrid` | 轴网对位：比较 SU 轴网与 Rhino 本地轴网，解出定位变换并保存校准（优先用选中的本地轴网）|
| `SuLinkClear` | 清空 `SU_Selection` 图层（丢掉所有累积的 SU 推送） |
| `SuLinkOn` / `SuLinkOff` | 手动起停 SU → Rhino 监听 |

## 启动行为

1. `OnLoad`：解包内嵌 py → `%APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink\`
2. 1.5 秒后：执行 `su_to_gh.py`，SU → Rhino 监听常驻
3. IronPython 还没就绪就每 1 秒重试，最多 12 次
4. 之后静默，只等 SketchUp 推选区过来

## 排错

- 日志：`%APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink\ghsulink.log`
- 加载失败只写日志、不弹窗（避免每次开机都弹）。
- 命令行没有 `SuLinkStatus`、也没有 `GhSuLink` 工具栏：
  1. 确认 Rhino 已彻底关闭后再跑 `install.bat`（Rhino 开着时文件拷不进去）
  2. 确认 `HKCU\Software\McNeel\Rhinoceros\8.0\Plug-Ins\9c4e1a2b-7d3f-4b58-8e61-a2c5f0d93b47` 存在
  3. 确认 `Plug-ins\GhSuLink.rhp` 与 `Plug-ins\GhSuLink.rui` 都在
  4. 确认 Rhino 8 版本 ≥ 8.20（.NET 8 运行时）；如果 Rhino 被切到旧运行库，插件不会加载

## 注意

- `Plugin.cs` 里的 `[Guid("9C4E1A2B-...")]` **不能随便改**，注册表键、RUI 的
  `plug_in_guid` 都跟着它走；改了 Rhino 会当新插件重新注册。
- 目标框架是 `net8.0-windows`，与 Rhino 8.20–8.35 默认的 .NET 8 运行时匹配；升到 Rhino 9 需要重新确认。
