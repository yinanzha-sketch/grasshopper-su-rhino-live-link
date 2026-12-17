# Grasshopper ↔ SketchUp 实时联动 · 使用手册

Rhino / Grasshopper 与 SketchUp 双向实时同步，不落盘、不走 .skp 导入导出。

- **GH → SU**：Grasshopper 的参数化几何直接出现在 SketchUp 里
- **Rhino → SU**：Rhino 文档里选中的物体直接出现在 SketchUp 的 `RH_Selection` 组
- **SU → GH**：SketchUp 里选中的物体 0.3 秒后出现在 Rhino 的 `SU_Selection` 图层

两边都是插件，开机即用，不需要每次开会话重新挂。

环境：Rhino 8.35 / SketchUp 2025–2026 / Windows。

---

## 0. 30 秒上手

| 你要做的事 | 操作 |
|---|---|
| 建立连接 | 开 Rhino，开 SketchUp，就这样 |
| 看有没有连上 | Rhino 命令行 `SuLinkStatus` |
| SU 选中 → Rhino | SU 里选物体，等 0.3 秒，看 Rhino `SU_Selection` 图层 |
| GH 选中 → SU | GH 画布选中电池 → Rhino 命令行 `SuLinkPush` |
| Rhino 选中 → SU | Rhino 里选物体 → 命令行 `SuLinkRhino`（或 `SuLinkRhinoLive` 自动跟随） |
| 换项目 | 先做一次坐标校准（第 4 节） |

---

## 1. 三个方向各怎么走

### 1.1 SketchUp → Rhino（自动，无需操作）

```
SU 选区变化
   → selection_push.rb 导出 ~/gh_sync_selection.json
   → GhSuLink 插件里的定时器（200ms）发现文件变了
   → 在 Rhino 重建 SU_Selection 图层
   → 你的 GhPython 电池读这个图层，定义自动重算
```

- 支持网格、组、组件、**只有线/边也能导**（462 条边会串成一条闭合折线，不是 462 个对象）
- 每次推送**整层重建**，所以清空选区 = 图层清空
- SU 没有 selection-changed 事件，靠 0.35s 轮询；连续拖拽会重复推，属正常

### 1.2 Grasshopper → SketchUp（手动触发）

两种情况：

**只推画布上选中的电池** —— 日常用这个
```
GH 里选中电池（1 个或多个）→ Rhino 命令行 SuLinkPush
```
会在 SU 里生成 `GH_<电池名>` 组，一次性，不注册监听，不会覆盖你正在看的东西。

**每次求解自动推全量** —— 慎用
```
Rhino 命令行 SuLinkLive     # 开/关
```
> 这份定义 430+ 电池，全量推一次要几千个网格。实测 dry-run 跑 5 分钟没有结果，
> 把 Rhino 单核吃满。**默认关闭**，只有轻量定义才建议开。
> 开启时不会写首帧，等下一次 GH 求解才写。

### 1.3 Rhino 文档对象 → SketchUp（两种方式）

不经过 Grasshopper，直接把 Rhino 当前文档里选中的东西导到 SU：

**一次性推选中物体** —— 日常用这个
```
Rhino 里选中 Brep / 曲面 / 拉伸 / 网格 / 曲线 / 点 / 块 → 命令行 SuLinkRhino
```
- 结果写进 SU 里独立的 `RH_Selection` 组，**不会覆盖** `GH_*` 组，反之亦然
- 材质按 Rhino 物体材质 → 物体颜色 → 图层颜色 取色，作为 `GHSyncMat_*` 材质进 SU
- 块（Block）会被展开，嵌套块逐层套变换
- 支持 `.3dm` 任何单位，导出时统一换算成 mm
- 没有选中物体时直接提示并保持 SU 里的旧几何不变

**跟随选区自动推**
```
Rhino 命令行 SuLinkRhinoLive     # 开/关
```
开启后每 0.5 秒检查一次 Rhino 选区；选区或物体包围盒变化就自动重推。
适合边选边在 SU 里看；处理大模型时建议还是用 `SuLinkRhino` 按需推。

---

## 2. 命令速查

Rhino 命令行：

| 命令 | 作用 |
|---|---|
| `SuLinkStatus` | 三个方向的实时状态 + 坐标校准摘要 |
| `SuLinkPush` | 把 GH 里选中的电池推去 SU |
| `SuLinkLive` | 开关「每次求解自动推全量」，默认关 |
| `SuLinkRhino` | 把 Rhino 里选中的物体推去 SU，一次性 |
| `SuLinkRhinoLive` | 开关「Rhino 选区变化时自动推」，默认关 |
| `SuLinkAlign` | 跑坐标诊断，判断偏移是否过期 |
| `SuLinkOn` | 手动启动 SU→Rhino 监听（自动启动失败时的补救） |
| `SuLinkOff` | 停止 SU→Rhino 监听 |

SketchUp 菜单 **Extensions → GH Sync**：

| 菜单项 | 作用 |
|---|---|
| Start / Stop File Watch | 起停 GH→SU 的文件监听 |
| Import Now | 立刻导入一次 payload |
| Push Selection to GH | 立刻把当前选区推去 Rhino |
| Watch Selection → GH | 开关选区自动推送 |
| Remember SU Materials / Apply SU Material to GH Groups | SU 原生材质映射 |
| Show Sync File Path | 显示交接文件路径 |

开发/排错用（Ruby 控制台）：

```ruby
GHSyncSUAuto.status
# => {server: true, push: true, watch: {watching: true, pushes: 56}, auto_started: true}
```

---

## 3. 文件都在哪

### 插件

| 东西 | 位置 |
|---|---|
| Rhino 插件 | `%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\GhSuLink.rhp` |
| 插件解包的 Python | `%APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink\` |
| 插件日志 | `%APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink\ghsulink.log` |
| SketchUp 插件 | `%APPDATA%\SketchUp\SketchUp 2025（或 2026）\SketchUp\Plugins\gh_sync_su*` |
| 源码 | 本仓库 `rhino-plugin/`、`sketchup-plugin/`、`bridge/`；AI 技能包在 `ai-skill/gh-su-live-link/` |

### 交接文件

| 文件 | 方向 | 说明 |
|---|---|---|
| `~/gh_sync_selection.json` | SU → Rhino | SU 导出的选区几何 |
| `~/gh_sync_payload.json` | GH / Rhino → SU | GH 预览几何或 Rhino 选区几何 |
| `~/gh_sync_align.json` | 全局 | 坐标校准，**只有一份**，跨项目共用 |

---

## 4. 坐标校准（换项目必做）

SU 和 Rhino 即使描述同一个建筑，模型原点也常常差几百米。不校准，几何会落在空地上。

**先诊断**：

```
Rhino 命令行 SuLinkAlign
```

输出三行包围盒对照 + 一句 verdict：

| verdict | 含义 | 处理 |
|---|---|---|
| overlaps the model → keep it | 校准正确 | 不用动 |
| lands OUTSIDE，但 raw 坐标能对上 | 偏移过期（上个项目的） | `reset_align()` 清零 |
| lands OUTSIDE，raw 也对不上 | 两边坐标系真的不同 | 用 `align_su.py` 重新校准 |

`SuLinkAlign` 还会提示「校准是用另一个 .skp 校的」，因为它记录了校准时那个 .skp 的路径。

**重校准**（三种方式，按现场条件选）：

```bash
# A. 精确：Rhino 里选中目标物体当锚点
_-RunPythonScript "<项目>\align_su.py"

# B. 自动：按包围盒尺寸指纹匹配
#    在 Rhino 里 ns['auto_align'](dry_run=False)

# C. 最实用：你手动挪对一次，我反算偏移
#    在 Rhino 里 ns['align_to_selected'](dry_run=False)
```

---

## 5. 升级 / 重新编译

> **改了 `bridge/*.py` 必须重新编译**，因为插件把 Python 内嵌成了资源。

```bash
cd rhino-plugin
dotnet build GhSuLink.csproj -c Release
copy artifacts\Release\net7.0-windows\GhSuLink.* dist\
install.bat          # 拷到 Plug-ins；Rhino 开着会提示先关掉
```

卸载：同目录 `uninstall.bat`（只删 Plug-ins 里三个文件，解包脚本保留）。

新电脑完整安装：

```bash
# 1) SketchUp 插件 + Python 桥接
python install.py --target "<项目目录>"
python install.py --check

# 2) Rhino 插件（预编译版直接装）
rhino-plugin\install.bat
# 或从源码编译
cd rhino-plugin && dotnet build GhSuLink.csproj -c Release && install.bat
```

`install.py` 会自动探测 SketchUp Plugins 目录（多版本取最新），内容相同跳过，不同先备份 `*.bak_<时间戳>`，可反复跑。

---

## 6. 排错

| 现象 | 先看什么 | 常见原因 |
|---|---|---|
| `SuLinkStatus` 不存在 | 日志 | 插件没加载 / Rhino 没重启 |
| SU 选了东西 Rhino 没反应 | `SuLinkStatus` 的 SU->GH 行 | 监听没起 → `SuLinkOn`；或校准把几何挪到屏幕外 |
| 几何落在几百米外的空地 | `SuLinkAlign` | 校准过期 → `reset_align()` |
| SU 里出现 `GH_xxx` 但没面 | 组的子组数 | 全隐藏的线框组，或面被 SU 平面容差拆掉 |
| `SuLinkPush` 说 nothing selected | GH 画布 | 没选中电池（不是 Rhino 里选物体） |
| Rhino 卡死 / 单核 100% | — | 全量推送中；别开 `SuLinkLive`，用 `SuLinkPush` |
| SU 导入慢 | payload 大小 | 面数上万时正常，先只推选中的电池 |

日志在哪：`%APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink\ghsulink.log`

---

## 7. 已知限制

- **一个对象一个材质**，不支持同一网格内按面上色（要在 GH 里拆成多个 Preview）
- **面数会变多**：偏离最佳拟合平面 >0.05mm 的多边形会被拆成三角（SU 的平面容差）。
  面数对不上先比面积，别按数量判错
- 只导出**折线**，圆弧/贝塞尔在 SU 里已离散成边，不还原真圆真弧
- 组内的隐藏线不导出；直接选中的隐藏边例外
- 坐标校准只有平移 + 旋转 + 缩放，没有两点法求解旋转
- 校准文件全局只有一份，换项目靠 `SuLinkAlign` 提示，不会自动切换
- SU 无 selection-changed 事件，轮询 0.35s
- `SuLinkLive` 对多电池定义不可用（全量推太慢），这是设计取舍不是 bug

---

## 8. 这版实测记录（2026-11-29）

- Rhino 8.35.26251 / SketchUp 2026 / dotnet SDK 8.0.204
- SU 插件：`GHSyncSUAuto.status` → server / push / watch 全绿，pushes 计数正常
- GH 选中 Mesh 电池 → 3557 个子组 / 5942 面 → SU `GH_merge` 组 3557 子组 / **5970 面**
  （+28 是平面容差拆的），0 空组，面积 ≈4362 m²
- SU 选中 462 条边 → Rhino 1 个对象 / 1 条闭合折线 / 463 点
- 插件 `dotnet build`：0 警告 0 错误；GUID 与内嵌脚本已在 .rhp 内核对
- **插件加载尚未在实机验证**（编译时装机前 Rhino 卡在一次全量 dry-run 里），
  首测请以 `SuLinkStatus` 为准

## 9. 2026-12-17 实测补记（Rhino 8 + SketchUp 2025）

- 环境：Rhino 8（Commercial）/ SketchUp 2025（非 2026）/ 无 .NET SDK（用 dist 预编译 .rhp）
- Rhino 侧：`install.bat` 必须写注册表 `HKCU\Software\McNeel\Rhinoceros\8.0\Plug-ins\{GUID}`
  的 `Name` + `FileName`；只把 .rhp 拷进 Plug-ins 目录 Rhino 8 **不会**自动加载
- 启动后 `ghsulink.log` 出现 `autostart: su_to_gh registered -> ... error=None` 即加载成功
- SketchUp 2025：`GHSyncSUAuto.status` → `server: true, push: true, watch.watching: true, auto_started: true`
- 端到端实跑：SU 建 1m 立方体并选中 → 0.5s 内 Rhino `SU_Selection` 图层出现 1 Mesh / 12 面；
  Rhino 建 1m 立方体选中 `SuLinkRhino` → 66ms 写出 payload → SU 出现 `RH_Selection` 组（1 子组）
