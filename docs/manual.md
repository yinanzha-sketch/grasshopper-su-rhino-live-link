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

### 1.1 SketchUp → Rhino（手动推送）

```
SU 里选好物体 → 点工具栏「推送选区」（菜单 Push Selection to GH）
   → selection_push.rb 导出 ~/gh_sync_selection.json
   → GhSuLink 插件里的定时器（200ms）发现文件变了
   → 在 Rhino 增量更新 SU_Selection 图层（同对象替换，其它保留）
   → 你的 GhPython 电池读这个图层，定义自动重算
```

- 支持网格、组、组件、**只有线/边也能导**（462 条边会串成一条闭合折线，不是 462 个对象）
- **层级保留**：SU 组 → Rhino 组（含嵌套组成员关系）；SU 组件 → Rhino **块定义 + 块实例**（同名定义共享一个 `InstanceDefinition`，可嵌套块；placement 保留）。对齐校准只作用在块实例放置上，定义内几何保持本地坐标
- 推送**累积**：选 A 再选 B，A 留在图层里；重新选中改过的 A 只替换 A 自己的对象（按 SU `persistent_id` 识别）
- 清空全部累积对象：Rhino 命令行 `SuLinkClear`
- **不点不推**：选中物体本身不会触发推送，只在点「推送选区」时导出，避免点选误把东西送过去
- 可选自动跟随：工具栏「监听 开」会恢复旧的 0.35s 轮询自动推送（默认关，「监听 关」关闭）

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
- **块与组保留**：Rhino 块 → SU 组件（每个块定义生成一个 SU 组件定义，实例共享定义；嵌套块还原为嵌套组件）；Rhino 组 → SU 组（取对象所属的第一个组，交叉/嵌套组不逐层展开）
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
| `SuLinkAlign` | 跑坐标诊断，判断偏移是否过期，并显示最近一次轴网对位结果 |
| `SuLinkGrid` | 轴网对位：比对 SU 轴网与 Rhino 本地轴网，求平移/旋转/缩放并保存校准（可先选中本地轴网）|
| `SuLinkClear` | 清空 `SU_Selection` 图层（丢掉所有累积的 SU 推送） |
| `SuLinkOn` | 手动启动 SU→Rhino 监听（自动启动失败时的补救） |
| `SuLinkOff` | 停止 SU→Rhino 监听 |

SketchUp 顶部同时出现 `GhSuLink` 工具栏（与 Rhino 同一套 9 个图标）：

| 按钮 | 动作 |
|---|---|
| 状态 | 弹窗显示 SU 侧状态（文件监听 / 选区监听 / 推送次数 / 校准摘要）|
| 校准 | 读 `~/gh_sync_align.json` 显示偏移与校准来源 `.skp`，来源不同会警示过期（重校仍在 Rhino 跑 `SuLinkAlign`）|
| 轴网对位 | 先发轴网去 Rhino：导出 SU 轴网线（只读，不改模型），Rhino 自动与本地轴网比对并确定定位原则 |
| Rhino → SU | 立即导入最近一次推送（Import Now）|
| GH → SU | 开关文件监听（新推送自动导入 SU）|
| 推送选区 | 当前选区一次性推去 Rhino 的 `SU_Selection` 图层（SU→Rhino 的默认入口）|
| 材质记忆 | Remember SU Materials，记住手工材质映射 |
| 监听 开 / 监听 关 | 可选：起停选区自动跟随（默认关，点「监听 开」才开启）|

SketchUp 菜单 **Extensions → GH Sync**：

| 菜单项 | 作用 |
|---|---|
| Start / Stop File Watch | 起停 GH→SU 的文件监听 |
| Import Now | 立刻导入一次 payload |
| Push Selection to GH | 立刻把当前选区推去 Rhino |
| Watch Selection → GH | 开关选区自动跟随（默认关）|
| Remember SU Materials / Apply SU Material to GH Groups | SU 原生材质映射 |
| Show Sync File Path | 显示交接文件路径 |

开发/排错用（Ruby 控制台）：

```ruby
GHSyncSUAuto.status
# => {server: true, push: true, toolbar: true, watch: {watching: true, pushes: 56}, auto_started: true}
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
| `~/gh_sync_grid.json` | SU → Rhino | SU 导出的轴网线段（轴网对位的前置文件）|
| `~/gh_sync_grid_result.json` | Rhino → SU | 轴网对位结果（RMS / 变换 / 通过或失败），SU「校准」弹窗读取 |
| `~/gh_sync_payload.json` | GH / Rhino → SU | GH 预览几何或 Rhino 选区几何 |
| `~/gh_sync_align.json` | 全局 | 坐标校准，**只有一份**，跨项目共用 |

---

## 4. 坐标校准（换项目必做）

SU 和 Rhino 即使描述同一个建筑，模型原点也常常差几百米。不校准，几何会落在空地上。

### 4.1 轴网对位（推荐的前置步骤：先发轴网，再发模型）

两侧都有同一套轴网时，轴线交点就是现成的同名控制点对，比选一个物体对包围盒精确得多。

**SketchUp 侧**：把轴网线放在名字含 `轴网 / 轴線 / 轴线 / AXIS / GRID` 的图层（tag）或组/组件里
（也可直接选中轴网线），然后点工具栏「轴网对位」（或菜单 **Extensions → GH Sync → Export Grid for Alignment**）。
它只读这些边线、换算成 mm 写进 `~/gh_sync_grid.json`，**不改模型坐标**；组内嵌套的边同样会被收集。
导出后弹窗会提示线段数，Rhino 若在运行会自动收到。

**Rhino 侧**（自动）：监听线程发现新的轴网文件就运行 `align_from_grid()`：
1. 取本地轴网候选：优先当前选区里的直线；否则把**每个**名字含 `轴网 / 轴线 / AXIS / GRID / gridline` 的图层
   单独作为候选（排除 `SU_Selection`、`SU_Grid`；例如模型里同时有 `A-ANNO-AXIS` 和遗留的 `old grid`，两者都会试）；
2. SU 导出会按 z 标高自动拆成多个轴网平面（实测一个模型同时带 -45 m 的 B1 轴网和 +5 m 的停车楼轴网，
   还混了 2700 多条轴号圆圈碎线），每个平面单独求解；短于该方向最长轴 20% 的碎线会被当作轴号/边框丢弃；
3. 各自识别轴网自身的主轴方向（模型整体是斜的也能算），把线段投影到轴网坐标系，合并 2 mm 内重合轴线，得到竖/横轴位置；
4. 两个方向各自用「平移搜索」做**部分重叠匹配**：不要求两侧轴数相同，公共轴对上即可（允许一侧多几根轴、
   另一侧只画了一部分，或混入重复轴线）；0°/90°/180°/270° 四种转角都试；
5. 匹配到的交点用闭式最小二乘求 2D 相似变换（平移 + 绕 Z 旋转 + 缩放；比例落在 1±2% 时按刚体重拟合，
   不把绘图误差吃进缩放），再折算回世界坐标；`dz` 取匹配轴网平面的 z 差；
   多个候选（不同转角/周期错位/不同标高/不同图层）按「变换后 SU 轴网覆盖本地轴网和 Rhino 模型的范围」打分，
   只有真正落回建筑上的那个才会被选中；
6. 残差 **RMS ≤ 5 mm** 才保存进 `~/gh_sync_align.json`（`method: "grid"`、`grid_rms`、`grid_max`、`grid_points`；
   2–5 mm 照常保存但提示检查），> 5 mm 判定失败、**不覆盖旧校准**；
7. 成功后只把匹配标高上的长轴线按求解结果画到 **`SU_Grid`** 图层（过滤掉轴号圆圈等碎线），视口里直接叠加核对；
   失败时按原始坐标画（若与模型相距很远就说明没定位成功），结果写回 `~/gh_sync_grid_result.json`，
   再调 `reimport()` 用新校准重放最近一次选区推送。

手动重跑：Rhino 命令 `SuLinkGrid`（会优先用你在 Rhino 里选中的本地轴网对象）。
查看结果：`SuLinkAlign` 末尾会带最近一次轴网对位，SU 侧「校准」弹窗也会显示通过/失败与 RMS。

**注意**：轴网只定 XY，Z 靠匹配轴网平面的 z 差；两侧轴数不必相等（按公共轴匹配），但每组轴线必须各自平行、
两组互相垂直；如果 Rhino 里混了旧轴网图层，会自动选匹配得上的那个，也可以在 Rhino 先选中正确轴网
（如 `A-ANNO-AXIS` 图层里的轴线）再运行 `SuLinkGrid` 强制只用选区。`SU_Grid` 图层只用于对照，不参与模型包围盒统计。

### 4.2 诊断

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
copy artifacts\Release\net8.0-windows\GhSuLink.* dist\
install.bat          # 拷到 Plug-ins + 写 HKCU 注册；Rhino 开着会提示先关掉
```

卸载：同目录 `uninstall.bat`（删 Plug-ins 里那 4 个文件，并删 HKCU 注册项；解包脚本保留）。
插件装好后 Rhino 顶部有 `GhSuLink` 工具栏（状态 / 校准 / Rhino→SU / GH→SU / Rhino 自动 /
GH 自动 / 监听开 / 监听关 共 8 个带图标按钮）。SketchUp 侧 `GhSuLink` 工具栏用的是同一套
图标，由 `rhino-plugin/tools/IconGen` 同时生成：`dotnet run --project tools/IconGen -- dist/GhSuLink.rui --su-icons "..\sketchup-plugin\gh_sync_su\icons"`。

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
| `SuLinkStatus` 不存在 / 无工具栏 | 注册表 + 日志 | 插件没注册或 Rhino 没重启：关掉 Rhino 重跑 `install.bat`；检查 `HKCU\Software\McNeel\Rhinoceros\8.0\Plug-Ins\9c4e1a2b-7d3f-4b58-8e61-a2c5f0d93b47`；Rhino 需 8.20+（.NET 8） |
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
- 校准文件全局只有一份，换项目靠 `SuLinkAlign` 提示，不会自动切换
- 轴网对位允许两侧轴数不同/只部分重叠（平移匹配公共轴），SU 多标高轴网自动按 z 拆开，轴号圆圈等短碎线自动丢弃；
  轴线须各自平行成两组（斜轴网可以，但两组必须互相垂直）；轴网只解 XY，Z 取匹配轴网平面的 z 差；
  Rhino 多个含轴网关键词的图层会逐个尝试，按「覆盖本地轴网 + 落回 Rhino 模型」打分选最优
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
