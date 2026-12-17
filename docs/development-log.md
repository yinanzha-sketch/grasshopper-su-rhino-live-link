# GH ↔ SketchUp 实时联动 · 开发记录

从 2026-11-19 到 11-29，两个项目、五个阶段，把「Rhino/Grasshopper 与 SketchUp 双向同步」
从一次性调试做到可以开机自启的插件。

本文记录**为什么这么设计、踩了什么坑、怎么定位的**。日常使用看 `GH-SU联动手册.md`。

---

## 摘要

| 阶段 | 时间 | 产出 | 关键突破 |
|---|---|---|---|
| 一 · 单向打通 | 11-19 | 文件信号量 + 轮询，端到端 0.5s | 放弃 .skp 导入导出，改走 json 交接面 |
| 二 · 双向 + 通用化 | 11-20 | `gh_su_live.py`、`selection_push.rb`、`su_to_gh.py` | 「面破碎」真因是英寸/毫米和负索引 |
| 三 · 坐标校准 | 11-23 | `~/gh_sync_align.json` + 三种标定法 | 反算手动移动，spread=0 判定纯平移 |
| 四 · 沉淀成 skill | 11-25 | `gh-su-live-link` 技能包 + `install.py` | 换项目 5 分钟恢复链路 |
| 五 · 边线与选区 | 11-29 | 折线链化、选中电池推送、补漏面 | 平面容差 0.05mm 的定量判据 |
| 六 · 插件化 | 11-29 | `GhSuLink.rhp` | 开 Rhino 自动挂监听 |

最终形态：**两边的连接状态与 Rhino/GH 进程同生命周期，不依赖任何一次对话。**

---

## 0. 起点：为什么不用 .skp 导入导出

第一个决策就定了整个架构。候选三种：

| 方案 | 问题 |
|---|---|
| 每次从 GH 导出 .skp 再导入 SU | 覆盖用户手工编辑、材质丢失、文件锁、单向 |
| 通过 SU 的 Ruby API 直接建几何，不落文件 | 跨进程调用要常驻服务，Rhino 崩溃就断 |
| **写 json 到磁盘 + 对侧轮询 mtime** | **选中这个** |

选第三个的理由：交接面是一个**可读可 diff 的文件**，任何一侧崩了、重启了、换版本了，
另一侧不需要知道，看文件就行。代价是延迟（几百毫秒）和一次磁盘 IO —— 对设计推敲完全够用。

时间验证了这一点：后面所有功能（材质、边线、选区、校准）都是在这个骨架上长出来的，
从没因为架构问题返工。

---

## 1. 阶段一 · 单向打通（11-19）

### 架构

```
GH SolutionEnd 事件
  → 解析式生成网格
  → 原子写 ~/gh_sync_payload.json
  → SU 插件每 0.12s 轮询 mtime
  → 原地重建 GH_Sync_Root 组
```

### 实测时序

| 环节 | 耗时 |
|---|---|
| 生成 + 写盘（187 个圆筒 / 213KB） | 60–85 ms |
| SU 轮询发现变化 | 250–300 ms |
| SU 重建（2245 面） | 210 ms |
| **端到端** | **≈ 0.5 s** |

### 坑

1. **`Geom::PolygonMesh` 会悄悄合并重合点**，payload 顶点序号与面索引错位，
   报 `point index N out of range`。→ 用 `add_point` 的返回值建 remap 数组再组面。
2. **GH `Extrude` 的 Brep `IsSolid=False`（开口管无端盖）**。导出时不该自己补端盖，
   否则 SU 里从「片」变「体」——用户当场发现。
3. **GH `Rectangle` 以平面原点居中**，板子在 -4000..4000，按 0..8000 算会取景全偏。
4. 布点落在板边界时圆悬在板外形成锯齿 → 圆心按半径内缩钳制。
5. SU 2026 的扩展**启动时没被注册加载**（`Sketchup.extensions` 为空），
   需要 `zz_gh_sync_autostart.rb` 主动 `require` 兜底。
6. GUI 进程无法由工具调用拉起，必须用户手动开窗口。
7. 材质：每换一色会新建 `GHSyncMat_*`，必须清理旧材质，否则拖色板会堆垃圾。

### 关键机理：GhPython「源组件」只求解一次

想把注册动作搬进 GH 定义内部，于是加了 GhPython 电池 `SU_Push`。

> **无输入电池属于源组件**，GH 只在**定义加载时**求解一次，之后拖任何滑块都不会再触发它。

所以不能让它每次算网格，而是让它在那唯一一次执行里**把 `SolutionEnd` 监听装上**，
之后走事件驱动。反例也踩过：一开始把写盘逻辑放电池里，结果只在加载时写一次，拖滑块没反应。

### 抢文件

12ms 级轮询 + 「删除再改名」= 抢文件：SU 正在 `File.read` 时 Rhino `os.remove` 报
`Errno 13`，写盘静默失败。

修法两条：写侧 `_publish()` 重试 12×12ms，仍失败就地覆盖；读侧解析失败时把 `@last_mtime`
复位成 nil，下个 tick 重试（原实现先设 mtime 再解析，解析失败就永久丢掉这次更新）。

附带：IronPython 2.7 没有 `os.replace`，要 `getattr(os, 'replace', None)` 兜底。

---

## 2. 阶段二 · 双向 + 通用化（11-20）

换到雄安科技馆项目，一次性写的桥不够用了。

### 2.1 通用桥 `gh_su_live.py`

不绑定具体电池 GUID，导「GH 当前预览的东西」：

- **只推终端输出**（被下游消费的端口视为构造线）
- Brep/Surface/Extrusion → 网格；Curve → 折线；Point → 十字
- 非平面四边形按容差拆三角（否则 SU 静默丢面，只剩线）
- 每个对象带材质：Custom Preview → 引用对象材质/对象色/图层色 → Colour Swatch
- `payload.root` 决定 SU 里建哪个组，多定义互不覆盖

### 2.2 SU 原生材质通道

GH 只送 RGB 太素，用户要「SU 里那种真实材质」。`20261118.skp` 有 270 个材质，125 个带贴图。

材质优先级：**SU 映射表 > payload `name` > `texture` > `color`**。
映射表挂在根组 attribute 上，作用是让「SU 里手工刷的材质」在 GH 刷新后不被冲掉（实测有效）。

三个 SU API 坑：

- `Material#texture = 另一个 Texture` → `ArgumentError`，只能给路径
- `Texture#size=` 必须吃 `Length`（`3000.mm`）；传裸数字按英寸算，3000 变 76200mm
- 库材质 `Texture#filename` 只有文件名，要 `Texture#write` 导到 `%TEMP%` 再赋

### 2.3 反向通道：SU 选区 → Rhino

新增 `selection_push.rb`（轮询选区签名，0.35s）+ `su_to_gh.py`（Rhino 侧读文件、重建图层）。
防回环靠 `gh_sync/root` 属性：选中 `GH_*` 组再推送返回 nil。

### 2.4 三个真 bug：「没反应」和「面破碎」

| 现象 | 真因 | 修法 |
|---|---|---|
| 文件更新到处理隔 **36 秒** | `RhinoApp.Idle` 只在完全空闲时触发 | 换 `System.Windows.Forms.Timer`(200ms)，timer+handler 存 `AppDomain.SetData` 防 GC |
| 45m 的板变成 1.7m，面碎成一团 | SU 内部**恒为英寸**，`Point3d#x` 是 inch 数值 | 全部坐标 `.to_mm`；0.1mm 焊接容差因此从 2.54mm 纠正回来——**这才是"面破碎"的根因** |
| 同色对象被并成一个网格 | bucket key 只有 color | 改成 `"#{name}|#{color}"` |

### 2.5 最漂亮的一次排查：负索引

「进来的都是破面」，但顶点坐标是对的。

> `Geom::PolygonMesh#polygons` **用负索引标记每个多边形的最后一个顶点**：
> `[-1, 2, 3]` 实际是顶点 1/2/3，`min_idx` 会是 -5 / -9 这种。

原样写 `points[entry - offset]` → Ruby 从数组尾部取点 → 每个面都错位 → 破面。
改成 `points[entry.to_i.abs - offset]`。

**从此确立了排查标准：不靠看图，靠不变量。**

```ruby
# Rhino 侧
V - E + F == 2  且  IsClosed  且  border == 0    # 封闭体基准
# border 的算法
TopologyEdges.GetConnectedFaces(i).Length < 2
```

修完后 `组件#179`（26 面立柱）= V48 E138 F92 euler=2 closed ✅。
反面案例也重要：`组#7` 源数据就是 `{2:12, 1:80, 0:2}`，82 条边界边 —— **源本身开放，
Rhino 忠实还原，不算 bug**。搞清这一点省了大量无效"修复"。

### 2.6 一个试了多次才放弃的方案

`GH_GeometryPipeline` 想用脚本建：

- `doc.AddObject()` 建的电池 `ProxySourceCount` 恒 0、`VolatileData` 恒空
- `CreateProxySources()` / `RelinkProxySources(doc)` / `CollectData()` 都救不回来
- proxy source 只由 UI 的 "Set one Layer" 建立，重建 GUID 变了也失效

→ 最终删掉脚本建的电池，改让用户手动拖，或用 GhPython 直接读图层
（`ZuiPythonComponent` + 清空默认参数 + `RegisterOutputParam(Param_Geometry())`，输出变量名 `out`）。

---

## 3. 阶段三 · 坐标校准（11-23）

换到南宋皇陵博物馆项目，用户报「坐标有差异」。

### 诊断：通道没错

payload 顶点 bbox 和 Rhino 收到 mesh bbox **逐位一致**：

```
min [470969.86, 419574.16, 3.87]   max [473565.14, 466642.63, 3453.86]
```

差异来自两个文件本身覆盖**不同区域**（Rhino 是屋顶，SU 是墙/幕墙），差约 50 万 mm。

顺带破了个疑案：`Sketchup::Group#bounds` 会给膨胀后的世界 bbox（宽 12548，实际顶点只有 2595）。
**判断几何范围要用顶点算，别用 `bounds`。**

### 校准层设计

变换公式固定为 **先 scale → 再绕世界 Z 旋转 → 再平移**，手工算顶点，不用 Transform 矩阵（避免顺序坑）。
偏移持久化在 `~/gh_sync_align.json`，每次导入自动套用。

三种标定方式，按现场条件选：

| 方式 | 做法 | 适用 |
|---|---|---|
| A 锚点 | SU 选区中心 → Rhino 选中对象中心 | 两边有对应物体 |
| B 尺寸指纹 | 拿 SU 选区 (w,d,h) 在 Rhino 全模型找同尺寸，唯一命中才套用 | 结构对应但位置未知 |
| C 反算 | 用户手动挪对一次，逐对象 bbox 相减 | **最实用** |

方式 C 的判据：14 个对象的 dx/dy/dz 完全相同、**spread = 0.0** → 纯平移，没有旋转缩放。
这次得 `dx=561324.17, dy=1156563.95, dz=16943.79`，重导后与手动位置 drift 全部 <0.05mm。

### 两个坑

- **`NewSolution(True)` 会把 Rhino 卡死**：799 电池的定义同步解算一次超过请求超时。
  改 `NewSolution(False)` 异步。**任何 GH 文档都别用同步解算。**
- `save_align` 用 `open(...,'wb')` + `json.dumps(str)` 在 CPython 3 报 `TypeError`，
  改文本模式 `'w'`，IronPython 2 和 CPython 3 都能跑。

### 校准的代价

全局只有**一份** `gh_sync_align.json`。换项目时旧偏移不会自动失效 —— 后果很隐蔽：
几何没报错，只是落在 700 米外的空地上。这个坑在 11-29 又踩了一次，才补上
`source` 字段（记录校准时的 .skp 路径）和 `doctor()` 三行对照诊断。

---

## 4. 阶段四 · 沉淀成 skill（11-25 / 11-29）

前四个阶段的所有知识都散在对话里，换会话就丢。于是做成技能包：

- 加 YAML frontmatter（中英触发词），能被自动命中
- **§0 新环境接入清单 6 步**：选对 SU 端口 → 查两条监听 → 补挂 `selection_push.rb`
  → 补挂 `su_to_gh.py` → 端到端验证 → 校坐标
- 故障表 +6 条，全部来自真实翻车
- `install.py`：自动探测 SU Plugins 目录、内容相同跳过、不同则备份 `*.bak_<时间戳>`，**幂等**

第 2 步写进文档是有代价换来的：这次换项目卡在「`GHSyncSU::Server` 在，但 `SelectionPush` 没定义」
—— 扩展加载器只 require 了 `server.rb`。后来在 `zz_gh_sync_autostart.rb` 里补了 `ensure_push`，
开 SU 即有。

---

## 5. 阶段五 · 边线与选区（11-29 上午）

### 5.1 只选线也要能同步

用户要「SU 里只选线也能推过去」。

- 直选的边**一律导出**（含隐藏）；组内递归只导可见线框边（`faces.empty?`）
- 462 条散边 → `chain_segments` 按 0.1mm 焊接 → 节点度数≠2 处断开 → **1 个对象、1 条闭合折线、463 点**
  （否则 462 条边 = 462 个 Rhino 对象，没法用）
- 预算：`MAX_EDGES=20_000`、`MAX_FACES=40_000`

大组验证：7854 面 + 16 线框边 → 5 Mesh + 23 PolylineCurve，边只导了 27 条，
**没有**把 14372 条面边界重复导出。

### 5.2 只推 GH 选中电池

用户要在 430 电池的定义里只看某一步。`gh_push_selected.py` 一次性推送，不注册监听。

两个陷阱：

- GH 对不少对象报 `Hidden=True`（这台机器的 `Merge` 就是），原可见性过滤会把选中结果全吃掉
  → **选中模式必须绕过可见性判断**
- 选中电池若 feeds 别的组件，原「只推终端输出」规则也会把它删掉 → 选中模式清空 consumed

### 5.3 漏面：39 个面的真因

用户报「有的面漏掉了」。排查链条值得记：

1. payload 5922 面里，退化面 / 重复面 / 零面积面**全是 0**
2. 逐个对象与 SU 对比 → 定位 39 个组，全是「1 个四边形 + 2 个三角」，各少 1 面，丢的都是四边形
3. 把四边形单独放空组试：`mesh.add_polygon` **全部成功**（228/228）→ 失败点在 `add_faces_from_mesh`
4. 试出判据是**偏离最佳拟合平面的距离**：≤0.048mm 全保留，≥0.051mm 全丢弃
   —— SU 平面容差 **≈0.05mm（0.002"）**，这是条定量线，不是"共面/非共面"的定性描述
5. 旧代码只在「整组一个面都没建成」时兜底，而同组另外 2 个三角完好，于是静默丢面

修法：

- `planar_tol = 0.05.mm`，超出才拆。最初用 0.005mm 多拆了 135 个纯平面四边形
- 拆法用**耳切**（投影到最佳拟合平面），凹多边形不能用扇形
- `add_faces_from_mesh` 之后**按面积验收**：`Σface.area` vs `Σ多边形面积`，缺口就整组按三角重建。
  **不能按面数验收** —— SU 会合并共面相邻面，面数天然偏少

结果：3582 组 / 5961 面 / 0 空组 / split=39 / repaired=0，1.5s；逐组面积验收 0 组缺失。

两个 API 细节：`Vector3d * Vector3d` 在这版是**叉积**，点积要 `.dot`；
`PLANAR_TOL` 用常量时 `load` 重载不会更新（`unless defined?` 直接跳过），必须改成方法。

---

## 6. 阶段六 · 插件化（11-29 下午）

### 问题

SU 侧早就是插件（`zz_gh_sync_autostart.rb` 自启），但 Rhino 侧一直靠
`_-RunPythonScript su_to_gh.py` 手动挂监听 —— **重启 Rhino 就断**，而用户不会记得。

### 选型

| 方案 | 结论 |
|---|---|
| Rhino 启动脚本 / 宏 | Rhino 8 没有可靠的「开机跑脚本」入口 |
| 把逻辑全用 C# 重写 | `su_to_gh.py` + `gh_su_live.py` 近 50KB，重写风险高、行为容易漂 |
| **C# 插件 + 内嵌 Python** | **选中**：插件只做「加载、解包、定时、转发命令」，逻辑留在已验证的 py 里 |

编译链照抄本机已在跑的 `GhAiAssistant` 工程：`net7.0-windows`、`TargetExt=.rhp`、
`dotnet build` 后拷进 `%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\`。dotnet SDK 8.0.204 可用。

### 结构

```
GhSuLink.rhp
  ├ LoadTime = AtStartup
  ├ OnLoad: 解包 3 个内嵌 py → %APPDATA%\...\GhSuLink\
  ├ 1.5s 后 WinForms Timer → 跑 su_to_gh.py（IronPython 没起来则重试 12×1s）
  └ 命令: SuLinkStatus / On / Off / Push / Live / Align
```

把 py 做成 `EmbeddedResource` 是关键决定：插件不依赖项目目录还在不在，
也不会出现「插件版本和脚本版本不一致」。代价是**改了 py 必须重新 build**。

### 三个不查源码就踩的坑

1. **`Rhino.Runtime.PythonScript.Output` 是 `Action<string>` 回调，不是 string**。
   想抓 `print` 得 `prop.SetValue(py, new Action<string>(s => sb.Append(s)))`。
   用反射接，签名变了就降级为"没抓到输出"而不是崩溃。
2. **IronPython 2.7 里 `exec(a, b)` 是语法错误**，要写 `exec code in ns`。
   而且不能 `open(p,'rb').read()`（源码里有中文注释会炸），
   统一 `codecs.open(p,'r','utf-8').read()` 再 `compile(...)`。
3. **GUID 必须写在 PlugIn 类上**，否则每次加载 Rhino 都当新插件。

### 一个必须做的让步

`SuLinkLive`（每次求解自动推全量）**默认关闭**。

原因：这份定义 430+ 电池，全量 dry-run 跑 5 分钟没出结果，把 Rhino 单核吃满、
MCP 端口都不应了。日常用 `SuLinkPush`（只推选中）足够。

设计上做了让步而不是硬扛：`SuLinkLive` 注册时用
`ns['write_once'] = lambda: None` 临时屏蔽首帧全量写，等下一次求解才写。

### 让插件能反向调用脚本

py 脚本执行完，模块命名空间就没人引用了。于是在 `su_to_gh.py` / `gh_su_live.py`
的 `register()` 里往 `AppDomain` 槽位多存一个 `'ns': globals()`，
插件之后就能 `slot['ns']['summary']()`、`slot['ns']['unregister']()`。
改动一行，向后兼容（老的手动 `_-RunPythonScript` 流程照样跑）。

---

## 7. 关键设计决策复盘

| 决策 | 备选 | 为什么这么定 |
|---|---|---|
| 磁盘 json 做交接面 | 内存共享、socket、直接 API 调用 | 崩溃/重启/换版本都能自愈，可读可 diff |
| 语义化几何重建 | 直接搬 SU 内部结构 | 只传必要信息（顶点/面/材质名），两侧解耦 |
| 全部坐标 `.to_mm` | 信任 SU 的单位设置 | SU 内部恒为英寸，跟用户设置无关 |
| 按面积验收面数 | 按面数对比 | SU 会合并共面面，面数天然偏少 |
| 平面容差 0.05mm | 0.005mm（更"安全"） | 更严会多拆 135 个纯平面四边形，凭空多对角线 |
| 校准全局单份 | 每项目一份 | 项目切换靠 `doctor()` + `source` 提示，避免文件管理成本 |
| 校准手动反算 | 两点法求解旋转 | 实际两模型只差平移，`rot` 字段留着但没算法 |
| 插件内嵌 py | 插件 shell 到项目里的 py | 版本一致、可移植；代价是改 py 要 rebuild |
| live 默认关 | 默认开 | 多电池定义全量推会卡死 Rhino，宁可手动 |

---

## 8. 踩坑总表

### SketchUp API

- `Geom::PolygonMesh` 会静默合并重合点 → 必须用 `add_point` 返回值建 remap
- `PolygonMesh#polygons` **负索引**表示多边形最后一个顶点
- `polygon_at(i)` 在 SU 2026 返回 nil → 用 `mesh.polygons`
- 内部单位恒为 inch，`Point3d#x` 是 inch 数值
- 平面容差 0.05mm，超限多边形被 `add_faces_from_mesh` **静默丢弃**
- `add_faces_from_mesh` 之后要按面积验收，不能按面数
- `Group#bounds` 会膨胀，几何范围用顶点算
- `Material#texture=` 只吃路径；`Texture#size=` 只吃 `Length`
- 库材质 `Texture#filename` 只有文件名，要 `Texture#write` 导出
- `Vector3d * Vector3d` 是叉积，点积用 `.dot`
- 没选 `selection-changed` 事件，只能轮询
- `load` 重载时 `CONST = x unless defined?(CONST)` 不更新 → 改方法

### Rhino / Grasshopper API

- `RhinoApp.Idle` 只在完全空闲触发，鼠标一动就停 → WinForms Timer
- `ObjectAttributes.Name` 只接受 unicode，UTF-8 字节串会静默变 None
- `AddMesh` 拒收退化面 → `CombineIdentical` + `CullDegenerateFaces`
- `NewSolution(True)` 同步解算会卡死 → 用 `False`
- `GH_GeometryPipeline` 必须从 UI 拖，脚本建的一定不工作
- `IGH_DocumentObject.Hidden` 可能为 True 但仍在预览
- `GH_DocumentIO.SaveQuiet(path)` 是唯一可用的保存方式
- `PythonScript.Output` 是 `Action<string>`
- `PlugIn` 类必须有 `[Guid]`

### Python 运行时

- IronPython 2.7 没有 `os.replace`
- IronPython 2.7 `exec(a, b)` 语法错误，要 `exec a in b`
- 读 UTF-8 源码用 `codecs.open` + `compile`，别 `open(...,'rb')`
- `open(...,'wb')` + `json.dumps(str)` 在 CPython 3 报 bytes-like
- `AppDomain.SetData` 只存引用，**timer 和 handler 都要存**，否则被 GC 静默收走

### 工程 / 环境

- GUI 进程无法由工具拉起，只能让用户手开
- 同一台机器可能开多个 SU 实例，**每个一个端口**，MCP 默认连的不一定是你想要的
- SU 2026 扩展启动时可能没被注册加载
- 全局校准文件换项目不失效，要 `source` 字段 + `doctor()`

---

## 9. 方法论：三次定位经验

1. **用不变量验算，不靠看图**
   面破碎查了半小时没头绪，改用 `V-E+F`、`IsClosed`、边界边计数，一次就定位到负索引。
   看图只能告诉你"碎了"，算不变量能告诉你"哪里错了"。

2. **先证明通道对了，再怀疑数据**
   「坐标有差异」最后证明通道逐位正确，差异来自两个文件本身内容不同。
   如果不先做这个对照，会去改一个本来正确的变换。

3. **先 dry-run，再决定推什么**
   799 电池 → 2007 对象 / 122 万面，推过去 SU 必崩。阈值：>15 万面要分段，>30 万面 SU 基本卡死。

---

## 10. 遗留与下一步

| 项 | 状态 |
|---|---|
| 插件加载实机验证 | 编译时装机前 Rhino 卡在全量 dry-run，尚未跑通首测 |
| 全量 GH→SU | 对 430+ 电池定义不可行，`SuLinkLive` 默认关 |
| 校准旋转 | `rot` 字段留着，没有两点法求解 |
| 校准多项目 | 全局一份，靠 `doctor()` 提示，不自动切换 |
| 贴图 UV | 用 SU 默认投影，曲面拉伸；没做逐面 `position_material` |
| 面朝向 | 沿用 Rhino 网格绕向，SU 不统一（背面着色属正常） |
| `gh_su_live` 固化 | 仍是「每次 exec 注册」，没进 .gh 电池（插件已自动处理） |

---

## 11. 数据速查

| 指标 | 值 |
|---|---|
| 端到端延迟（GH → SU） | ≈0.5 s |
| 同方向（SU → Rhino） | 0.2–0.5 s |
| 写盘节流 | 最短 0.18s，空闲滞后 0.10s |
| SU 选区轮询 | 0.35 s |
| Rhino 侧定时器 | 200 ms |
| 平面容差 | 0.05 mm（SU 硬门槛） |
| 顶点焊接容差 | 0.1 mm |
| 边 / 面上限 | 20 000 / 40 000 |
| 实测：462 边 | 1 对象 / 1 折线 / 463 点 / 833 m |
| 实测：选中 Merge | 3557 子组 / 5942 面 → SU 5970 面（+28 拆面） |
| 实测：全量 dry-run | 2007 对象 / 122 万面 / 5 分钟未完成 |
| 校准示例 | dx=561324.17 dy=1156563.95 dz=16943.79，drift <0.05mm |
