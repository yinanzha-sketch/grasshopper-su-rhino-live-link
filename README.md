# Grasshopper ↔ SketchUp ↔ Rhino 实时联动

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![Platform: Windows](https://img.shields.io/badge/Platform-Windows-0078D4)
![Rhino 8](https://img.shields.io/badge/Rhino-8-1F6F5C)
![SketchUp 2025+](https://img.shields.io/badge/SketchUp-2025%2B-005F9E)
![.NET 7](https://img.shields.io/badge/.NET-7.0-512BD4)

Rhino / Grasshopper 与 SketchUp 之间的**双向实时几何同步**。
不落盘模型文件、不走 `.skp` 导入导出：两边各装一个插件，开机即连。

| 方向 | 效果 |
|---|---|
| **GH → SU** | Grasshopper 的参数化几何直接出现在 SketchUp 里（可只推画布选中的电池） |
| **Rhino → SU** | Rhino 文档里选中的 Brep / 网格 / 曲线 / 点 / 块直接出现在 SketchUp 的 `RH_Selection` 组 |
| **SU → Rhino** | SketchUp 里选中的物体、组、组件、网格、甚至只有线，0.3 秒后出现在 Rhino 的 `SU_Selection` 图层 |

> 环境：Windows / Rhino 8 / SketchUp 2025 或 2026（已实测 2025）/ .NET SDK 8（编译目标 `net7.0-windows`）

---

## 仓库结构

```
.
├── README.md
├── LICENSE                 MIT
├── CHANGELOG.md
├── install.py              一键装 SketchUp 插件 + Python 桥接
├── docs/
│   ├── manual.md           使用手册：命令、流程、排错、已知限制
│   ├── development-log.md  开发记录：阶段、决策、踩坑总表
│   └── ai-skill.md         WorkBuddy AI 技能说明（SKILL.md 原文）
├── rhino-plugin/           Rhino 8 插件源码 + 成品
│   ├── dist/               预编译好的 GhSuLink.rhp（可直接安装）
│   ├── install.bat / uninstall.bat
│   ├── *.cs / GhSuLink.csproj / global.json
│   └── README.md
├── sketchup-plugin/        SketchUp 插件（Ruby）
│   ├── gh_sync_su.rb
│   ├── zz_gh_sync_autostart.rb
│   ├── gh_sync_su/         main / server / selection_push
│   ├── install.bat
│   └── README.md
├── bridge/                 Python 桥接脚本（四个已被插件内嵌，这里为源码/备用）
│   ├── su_to_gh.py         SU → Rhino 监听与图层重建
│   ├── gh_su_live.py       GH → SU 全量桥接（慎用）
│   ├── gh_push_selected.py GH → SU 只推选中电池
│   ├── rhino_to_su.py      Rhino → SU 推送选中的 Rhino 物体
│   ├── align_su.py         坐标校准
│   └── README.md
└── ai-skill/               给 WorkBuddy AI 用的完整技能包
    └── gh-su-live-link/    SKILL.md + scripts/ + rhino_plugin/
```

---

## 安装

**两边都要装，装完各重启一次。** 先关掉 Rhino 和 SketchUp。

### 1. Rhino 侧

```bat
rhino-plugin\install.bat
```

或手动把 `rhino-plugin\dist\` 里的三个文件拷到
`%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\`，**再在 Rhino 里用 `PluginManager` install 一次该 `.rhp`**。
Rhino 8 不会因为文件拷进了目录就自动加载——还需要注册表项
`HKCU\Software\McNeel\Rhinoceros\8.0\Plug-ins\{9C4E1A2B-7D3F-4B58-8E61-A2C5F0D93B47}` 下的
`Name` 和 `FileName` 两个值，`install.bat` 会自动写好。

重启 Rhino 后命令行输入 `SuLinkStatus`，看到 `SU->GH : SU->Rhino layer=...` 即为成功。

### 2. SketchUp 侧

```bat
sketchup-plugin\install.bat
```

或手动把 `gh_sync_su.rb`、`zz_gh_sync_autostart.rb` 和 `gh_sync_su/` 整个文件夹
拷到 `%APPDATA%\SketchUp\SketchUp <你的版本，如 2025 或 2026>\SketchUp\Plugins\`
（`install.bat` 会自动挑本机最新的 SketchUp 版本目录）。

重启 SketchUp 后菜单 **Extensions → GH Sync** 应出现；Ruby 控制台跑
`GHSyncSUAuto.status` 应返回：

```ruby
{server: true, push: true, watch: {watching: true}, auto_started: true}
```

也可以命令行一次装好 SketchUp 插件，并把 Python 桥接拷进你的项目目录：

```bash
python install.py --target "C:\path\to\project"
python install.py --check        # 只检查，不动文件
```

---

## 日常就四条

| 想做的事 | 操作 |
|---|---|
| 建连接 | 开 Rhino + 开 SketchUp，不用管 |
| SU 选中 → Rhino | SU 里选物体，等 0.3 秒，看 Rhino 的 `SU_Selection` 图层 |
| GH 选中 → SU | GH 画布选中电池 → Rhino 命令行 `SuLinkPush` |
| Rhino 选中 → SU | Rhino 里选物体 → Rhino 命令行 `SuLinkRhino`（或 `SuLinkRhinoLive` 跟随选区自动推） |

**换项目先校一次坐标**（`SuLinkAlign` 看诊断），否则几何会落在几百米外的空地上。
详见 [`docs/manual.md`](docs/manual.md) 第 4 节。

### Rhino 命令速查

| 命令 | 作用 |
|---|---|
| `SuLinkStatus` | 三个方向的实时状态 + 坐标校准摘要 |
| `SuLinkPush` | 把 GH 画布上选中的电池推去 SketchUp |
| `SuLinkLive` | 开关「每次 GH 求解自动推全量」，**默认关闭** |
| `SuLinkRhino` | 把 Rhino 里选中的物体一次性推去 SketchUp |
| `SuLinkRhinoLive` | 开关「Rhino 选区变化时自动推送」，默认关 |
| `SuLinkAlign` | 坐标诊断（`doctor()`），判断偏移是否过期 |
| `SuLinkOn` / `SuLinkOff` | 手动起停 SU → Rhino 监听 |

完整命令、SketchUp 菜单、排错表见 [`docs/manual.md`](docs/manual.md)。

---

## 重新编译 Rhino 插件

`rhino-plugin/` 是可编译工程（`net7.0-windows`），依赖本机 Rhino 8 的
`RhinoCommon.dll` 与 `Grasshopper.dll`（csproj 里的 `RhinoInstallDir`，装在别处就改它）。

插件把 `bridge/` 下的四个 `.py` 内嵌为资源：

```bash
cd rhino-plugin
dotnet build GhSuLink.csproj -c Release
# 产物：artifacts/Release/net7.0-windows/GhSuLink.rhp
# 拷进 dist/ 后跑 install.bat，或直接跑 install.bat（没有 dist 时自动用 artifacts）
```

> **改了 `bridge/*.py` 必须重新 build**，否则 `.rhp` 里跑的仍是旧脚本。

---

## 原理一句话

```
SU 选区变化 → selection_push.rb 写 ~/gh_sync_selection.json
            → Rhino 插件定时器（200ms）读文件 → 重建 SU_Selection 图层

GH 选中电池 → gh_push_selected.py / gh_su_live.py 写 ~/gh_sync_payload.json
            → SU 文件监听器读文件 → 按电池名建 GH_<电池名> 组

Rhino 选中物体 → rhino_to_su.py 写 ~/gh_sync_payload.json（root=RH_Selection）
              → SU 文件监听器读文件 → 建 RH_Selection 组（不动 GH_* 组）
```

细节见 [`docs/development-log.md`](docs/development-log.md)。

---

## 已知边界

- `SuLinkLive`（每次 GH 求解自动推全量）**默认关闭**：430+ 电池的定义全量推一次要几分钟
  且会吃满 Rhino 单核。日常用 `SuLinkPush` 只推选中。
- SU 的平面容差是 **0.05 mm**，偏差更大的多边形会被拆成三角，所以导入后面数会比源多；
  对不上先比面积，别按面数判错。
- 坐标校准文件全局只有一份（`~/gh_sync_align.json`），换项目不会自动切换。
- 只支持折线；圆弧 / 贝塞尔在 SketchUp 侧已离散成边，不还原真圆真弧。

完整清单见 [`docs/manual.md`](docs/manual.md) 第 7 节。

---

## 关于 AI 技能包

`ai-skill/gh-su-live-link/` 是可直接复制到 `~/.workbuddy/skills/` 的完整技能包，
其 `SKILL.md` 与 [`docs/ai-skill.md`](docs/ai-skill.md) 一致；
`bridge/`、`rhino-plugin/`、`sketchup-plugin/` 是面向手动使用 / 发布的同一套源码。

---

## 许可证

[MIT](LICENSE)
