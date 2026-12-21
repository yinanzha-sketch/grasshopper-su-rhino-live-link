---
name: gh-su-live-link
description: "Use when linking Grasshopper / Rhino with SketchUp for live bidirectional geometry sync: pushing the current GH preview into a .skp, pulling SketchUp selections (meshes, groups, components, loose edges and wireframe lines) into a Rhino layer, mapping SU native materials onto GH output, or calibrating the coordinate offset between a .skp and a .3dm. 触发词：SU 实时联动、GH 推到 SketchUp、SU 里看效果、SU 选区同步到 Rhino、只选线也能同步、SU 的线/边同步、两个模型坐标对不上、gh_sync_su。"
domain: content
tags:
  - grasshopper
  - sketchup
  - rhino
  - live-link
  - coordinates
  - architectural-design
---

# GH ↔ SketchUp 双向实时联动

Grasshopper 的参数化几何实时进 SketchUp，SketchUp 里选中的几何实时进 Rhino。
**不落盘模型文件、不走 .skp 导入导出。**

`scripts/` 里是本 skill 的可直接部署版本（见文末「文件清单」），项目目录里的同名文件才是正在跑的，
改完记得两边同步。

---

## 0. 装一次：`scripts/install.py`

**新电脑 / 新会话第一步就是它**，两条命令之内把两边都铺好：

```bash
# 只装 SketchUp 插件（插件目录自动探测，支持多版本取最新）
python install.py

# 插件 + Python 桥接一起装到项目目录
python install.py --target "C:\Users\<你>\WorkBuddy\<项目>"

# 只看装到哪了，不动任何文件
python install.py --check
```

它做的事：

| 目标 | 内容 |
|---|---|
| `<Plugins>/gh_sync_su.rb` | 扩展注册入口 |
| `<Plugins>/zz_gh_sync_autostart.rb` | 静默自启：文件 watcher **+ 选区 watcher** |
| `<Plugins>/gh_sync_su/main.rb` | 菜单入口 |
| `<Plugins>/gh_sync_su/server.rb` | GH → SU 文件监听 |
| `<Plugins>/gh_sync_su/selection_push.rb` | SU → Rhino 选区导出 |
| `<Plugins>/gh_sync_su/toolbar.rb` | SU 侧 `GhSuLink` 工具栏（9 个图标按钮，与 Rhino 工具栏同一套图标）|
| `<Plugins>/gh_sync_su/grid_push.rb` | 轴网对位前置：导出 SU 轴网线到 `~/gh_sync_grid.json`（只读模型）|
| `<Plugins>/gh_sync_su/icons/*.svg` | 工具栏图标（IconGen 生成的 24px SVG）|
| `<target>/su_to_gh.py` | Rhino 侧监听 + 图层重建 + 坐标校准 |
| `<target>/align_su.py` | 一键对齐 |
| `<target>/gh_su_live.py` | GH → SU 通用桥接 |

已有文件内容不同会先备份成 `*.bak_<时间戳>`，内容相同则跳过，反复跑是幂等的。

> **为什么自启这么重要**：扩展加载器有时只 require 了 `server.rb`，
> `SelectionPush` 根本没定义，于是 SU → Rhino 静默失效且不报错。
> 现在 `zz_gh_sync_autostart.rb` 里 `start_push` 会补加载并 `start_watch(true)`，
> 开 SU 即有，不必再手动补挂。

装完重启 SketchUp，然后在 SU 里跑一次 `GHSyncSUAuto.status`，期望三行全绿：

```ruby
GHSyncSUAuto.status
# => {server: true, push: true, toolbar: true, watch: {watching: true, ...}, auto_started: true}
```

SketchUp 顶部同时出现 `GhSuLink` 工具栏（与 Rhino 同一套 9 个图标，按 SU 侧职责接线）：

| 图标 | 按钮 | SketchUp 侧动作 |
|---|---|---|
| 状态 | 状态 | 弹窗显示 SU 侧状态：文件监听开/关、选区监听与推送次数、校准摘要 |
| 校准 | 校准 | 读 `~/gh_sync_align.json` 显示偏移；与当前 .skp 不符时警示过期（校准仍在 Rhino 跑）；底部附轴网对位结果 |
| 网格+点 | 轴网对位 | 先发轴网去 Rhino：导出名字含 轴网/AXIS/GRID 的图层或组里的边线（只读），Rhino 自动与本地轴网比对并定定位原则 |
| 立方体→箭头 | Rhino → SU | 立即把最近一次推送导入当前模型（Import Now）|
| 网格→箭头 | GH → SU | 开关 GH / Rhino → SU 文件监听（自动导入）|
| 循环 + 立方体 | 推送选区 | 把当前选区一次性推去 Rhino 图层 `SU_Selection`（**SU→Rhino 的唯一默认入口**，不点不会推）|
| 循环 + 网格 | 材质记忆 | Remember SU Materials：记住手工材质映射 |
| 播放 | 监听 开 | 可选自动跟随：开启后选区一变化就自动推（默认关，容易误操作）|
| 停止 | 监听 关 | 关闭自动跟随，回到手动推送（默认状态）|

> 工具栏图标与 Rhino RUI 同源，由 `rhino_plugin/tools/IconGen` 一套图元生成：
> `dotnet run --project tools/IconGen -- dist/GhSuLink.rui --su-icons "..\sketchup-plugin\gh_sync_su\icons"`。

---

## 0.1 新环境接入清单

换项目、换电脑、或者隔了几天回来，按这 6 步走，5 分钟内能恢复全部链路。
（装插件见上一节；这里默认插件已在位。）

### 1) 先确认两边开的是哪个文件、哪个端口

SketchUp 常常同时开好几个窗口，**每个实例占一个端口**，MCP 默认连的那个不一定是你要的：

```
list_sketchup_instances()        # 看标题、路径、端口
use_sketchup_instance(port=...)  # 切过去，不做这步后面全是白忙
```

Rhino 侧用 `get_context` 看 `document_path`，顺便确认 `grasshopper_definition_count`。

### 2) 查两条监听在不在

Rhino 侧（`rhino_run_script`，CPython 3）：

```python
import System
d = System.AppDomain.CurrentDomain.GetData('su_to_gh')
print('su_to_gh :', bool(d))
print('gh_su_live:', bool(System.AppDomain.CurrentDomain.GetData('gh_su_live')))
```

SketchUp 侧（`eval_ruby`）：

```ruby
{ server: defined?(GHSyncSU::Server) ? 'yes' : 'no',
  push:   defined?(GHSyncSU::SelectionPush) ? 'yes' : 'no',
  watch:  (GHSyncSU::SelectionPush.status rescue nil) }.to_json
```

### 3) 补挂 SU 侧选区导出

先看自启有没有干完活：

```ruby
GHSyncSUAuto.status    # push: true / watch: {watching: true} 就应该没事
GHSyncSUAuto.start_push rescue nil   # 缺就补一次
```

如果连 `GHSyncSUAuto` 都没定义（自启脚本没被 SU 扫到），退回手动两步：

```ruby
pl = Sketchup.find_support_file('Plugins')
load File.join(pl, 'gh_sync_su', 'selection_push.rb')
GHSyncSU::SelectionPush.start_watch(true)   # true = 不弹窗
GHSyncSU::SelectionPush.status              # 期望 watching: true
```

> `zz_gh_sync_autostart.rb` 负责两个方向：SU ← GH 的文件 watcher，
> 以及 SU → Rhino 的选区 watcher。**只装 `gh_sync_su/` 而不装它，选区方向不会自启。**

### 4) 补挂 Rhino 侧监听

```python
ns = {'__name__': '__main__'}
exec(open(r'<项目>\su_to_gh.py', 'rb').read(), ns)   # 文件末尾 AUTORUN 会自动 register
print(ns['summary']())
```

期望输出带 `layer=SU_Selection`。`register()` 幂等（内部先 `_detach`）。

### 5) 跑一次端到端

SU 里选个物体 → 0.2–0.5s → Rhino `SU_Selection` 图层出现网格。
没反应就看 `SelectionPush.status` 的 `pushes` 有没有涨，以及 `summary()` 里的 `error`。

### 6) 校一次坐标（换项目必做）

见第 4 节。**不做这一步，推过去的几何会落在离建筑几百米的空地上。**

---

## 0.2 Rhino 插件 `GhSuLink`：一次编译，之后零对话

以前 Rhino 侧靠 `_-RunPythonScript su_to_gh.py` 手动挂监听，重启 Rhino 就断。
现在这部分固化成了真正的 Rhino 插件：**打开 Rhino 就自动连上**。

```bash
cd ~/.workbuddy/skills/gh-su-live-link/rhino_plugin
dotnet build GhSuLink.csproj -c Release     # net8.0-windows，引用 System\netcore\RhinoCommon
install.bat                                 # 拷到 Plug-ins + 写 HKCU 注册 + 注册 RuiFile
```

装完关掉 Rhino 再打开，命令行敲 `SuLinkStatus` 应该看到 `SU->GH : SU->Rhino layer=... imports=...`，
Rhino 顶部同时出现 `GhSuLink` 工具栏（9 个带图标按钮：状态、校准、轴网对位、Rhino→SU、GH→SU、
Rhino 自动、GH 自动、监听开、监听关）。

> 只把 `.rhp` 拷进 `%APPDATA%\McNeel\Rhinoceros\8.0\Plug-ins\` 不会加载；Rhino 要求
> `HKCU\Software\McNeel\Rhinoceros\8.0\Plug-Ins\9c4e1a2b-7d3f-4b58-8e61-a2c5f0d93b47`
> 下有注册项（`LoadMode=1`、`RuiFile` 指向 `GhSuLink.rui`）。`install.bat` 已经代劳。

插件干了什么：

| 时机 | 行为 |
|---|---|
| Rhino 启动（`LoadTime = AtStartup`）| 把内嵌的四个 py 解包到 `%APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink\` |
| 启动后约 1.5s | 自动执行 `su_to_gh.py` → SU→RH 监听常驻（IronPython 没起来会自动重试 12 次）|
| 之后 | 什么都不做，等 SU 推选区过来；命令随时可查/可停 |

命令：

| 命令 | 作用 |
|---|---|
| `SuLinkStatus` | 三个方向的实时状态 + 坐标校准摘要 |
| `SuLinkOn` / `SuLinkOff` | 手动起停 SU→Rhino 监听 |
| `SuLinkPush` | 把 GH 画布上选中的电池推去 SU（等价于 `gh_push_selected.py`）|
| `SuLinkLive` | 开关「每次 GH 求解自动推全量」，默认关 |
| `SuLinkRhino` | 把 Rhino 里选中的物体推去 SU（一次性，写 `RH_Selection` 组）|
| `SuLinkRhinoLive` | 开关「Rhino 选区变化时自动推」，默认关 |
| `SuLinkAlign` | 跑 `doctor()`，判断偏移是否过期，并显示最近一次轴网对位结果 |
| `SuLinkGrid` | 轴网对位：比对 SU 轴网与 Rhino 本地轴网，求平移/旋转/缩放并保存校准（优先用选中的本地轴网）|
| `SuLinkClear` | 清空 `SU_Selection` 图层（丢掉所有累积的 SU 推送） |

**Rhino → SU**（新增）：不经过 Grasshopper，直接把 Rhino 当前选中的
Brep / 曲面 / 拉伸 / 网格 / 曲线 / 点 / 块展开后写成同一份 payload，
`root` 固定为 `RH_Selection`，所以不会覆盖 `GH_*` 组。等价手动入口：
`_-RunPythonScript "<项目>\rhino_to_su.py"`。材质按 物体材质 → 物体颜色 → 图层颜色 取色。

**默认不自动开 `SuLinkLive`**：整份定义推一次是几千个网格，430 电池的定义要跑几分钟，
每次求解都推会把 Rhino 一起拖住。日常用 `SuLinkPush`（只推选中）就够。
真要开，`SuLinkLive` 注册时不写首帧，等下一次求解才写。

排错看 `%APPDATA%\McNeel\Rhinoceros\8.0\GhSuLink\ghsulink.log`，插件加载失败会写在里面而不是弹窗。
卸载用 `uninstall.bat`（删 Plug-ins 里 4 个文件并删 HKCU 注册项，解包脚本留着）。

> 源码单源在 `rhino_plugin/*.cs` + `scripts/*.py`：py 脚本是 `EmbeddedResource`，
> 改了 `scripts/su_to_gh.py` 必须重新 `dotnet build` 才会进插件。
> 工具栏图标与 `GhSuLink.rui` 由 `rhino_plugin/tools/IconGen` 生成：
> `dotnet run --project tools/IconGen -- dist/GhSuLink.rui`。

---

## 能力总览

| 方向 | 入口 | 产物 |
|---|---|---|
| GH → SU | `gh_su_live.py`（整份）/ `gh_push_selected.py`（只推选中）| SU 里 `GH_<定义名>` / `GH_<电池名>` 组 |
| Rhino → SU | `SuLinkRhino` / `SuLinkRhinoLive` / `rhino_to_su.py` | SU 里 `RH_Selection` 组 |
| 材质 | `server.rb` 的映射表 / payload `material` | SU 原生材质（贴图、透明） |
| SU → Rhino | `selection_push.rb` + `su_to_gh.py` | Rhino 图层 `SU_Selection`（Mesh + PolylineCurve）|
| 坐标校准 | `su_to_gh.py` 的对齐层 + `align_su.py` | `~/gh_sync_align.json` |

---

## 1. GH → SU：通用桥接 `gh_su_live.py`

早期那套 `gh_su_bridge.py` 是**专为圆形渐变立面写死**的（绑定圆的 GUID、板宽、出挑滑块），
任何别的定义都推不动。`gh_su_live.py` 不认具体组件，直接导「GH 里当前预览出来的东西」。

### 它做什么

1. **只推终端输出**：某组件输出若被别的组件消费，就是构造线（参考曲线、Merge 结果），跳过。
2. **几何转换**：Brep / Extrusion / Surface / Mesh → 网格；Curve → polyline；Point → 十字。
3. **非平面四边形自动拆三角**：SketchUp 的 `add_faces_from_mesh` 会**静默丢弃**非平面多边形，
   曲面放样后整片只剩边、没有面。桥接按 0.2mm 容差判断，扭的就拆成两个三角。
4. **每个对象自带材质**，优先级：`Custom Preview` 的 Material →（几何来自 Rhino 对象时）
   对象材质 → 对象颜色 → 图层颜色 → 定义里的 `Colour Swatch`。
5. **根组名随定义走**：`payload.root`，默认取 GH 文件名，没存盘就用 Rhino 文件名 → `GH_<slug>`。
   多套定义可以同时同步进同一个 .skp，**互不覆盖**。要固定就设 `ROOT_OVERRIDE`。

### 只推「选中的电池」

大定义不要整份推。在 GH 画布上选中那颗电池，然后跑：

```
_-RunPythonScript "<项目>\gh_push_selected.py"
```

输出示例：

```
GH_PUSH_SELECTED: 1 object(s) -> Merge
GH_PUSH_SELECTED: objects=3582 meshes=3582 faces=5922 lines=0 points=0
```

它和整份推送的区别：

| | 整份 `gh_su_live.py` | 选中 `gh_push_selected.py` |
|---|---|---|
| 范围 | 所有没被消费的终端输出 | 只取选中对象的输出，**被消费也照推** |
| Hidden / Preview 关 | 跳过 | **不跳过**（GH 对不少对象报 `Hidden=True`，跳过就什么都没有） |
| 监听 | 注册 `SolutionEnd`，每次解算都推 | 一次性，**不注册**，不会覆盖你在看的东西 |
| 根组名 | `GH_<定义名>` | `GH_<电池 NickName>`，多个电池 → `GH_<第一个>_<数量>` |
| 颜色 | 同左 | 从消费它的 Custom Preview 借颜色 |

两条硬规则：

- **选中什么都推什么**，包括中间步骤。想排除某些输出，别选那颗电池。
- 去重按几何指纹（`_geo_key`），所以同一个 Brep 被多个预览引用只推一次。实测 4470 个值去重后 3582 个。

> 一次只推一个电池最稳。真要推多个，一起选中即可，会合成一个 `GH_a_3` 组。

### 用法

```python
P = r'<项目>\gh_su_live.py'
g = {'__name__': 'gh_su_live', '__file__': P}
exec(compile(open(P).read(), P, 'exec'), g)
print(g['summary']())     # GH_concept_model  objects=4 faces=386 verts=373 mats=4  32ms
```

要固化进定义：把同样几行放进 GhPython 电池（电池是源组件，加载时跑一次，正好用来注册监听）。

### ⚠️ 面会静默少几个

推送成功不代表全到。`add_faces_from_mesh` 会挑掉不合格的多边形，**不报错、不提示**，
而且同组其它面照常建出来，所以"整组是空的"那种兜底根本不会触发 —— 结果是
`payload 5922 面 → SU 5883 面`，肉眼几乎看不出来。

真因是**共面性**，不是退化面（实测 5922 个三角面里退化面、重复面、零面积面全是 0）：

| 偏离最佳拟合平面的距离 | SU 的处理 |
|---|---|
| ≤ 0.048 mm | 保留（包括 0.026、0.048 这些明显不平的） |
| ≥ 0.051 mm | **丢弃** |

也就是说 SU 自己的平面容差约 **0.05 mm（≈0.002 英寸）**，与偏差大小之外的任何因素无关。
Rhino 的 brep 转网格后常有这种"差几百分之一毫米"的四边形，正好落在这条线外面。

现在导入器（`server.rb` 的 `import_mesh`）分两步处理：

1. `planar_tol`（0.05 mm）以内的多边形原样保留，超出的先按耳切拆成三角；
   只拆该拆的，纯平面四边形不会被拆成一对三角形。
2. `add_faces_from_mesh` 之后**按面积验收**（`Σface.area` vs `Σ多边形面积`），
   还有缺口就整组按三角重建。判据必须是面积 —— SU 会把共面相邻面合并，
   面数天然比 payload 少，拿面数比对会误判。

验收命令（SU 里跑，逐组比面积）：

```ruby
# 0 组缺失即为完整
root = Sketchup.active_model.entities.grep(Sketchup::Group).find { |g| g.name == '<根组名>' }
```

重导一次即可补齐：`GHSyncSU::Server.import_payload(JSON.parse(File.read(File.join(Dir.home,'gh_sync_payload.json'))))`，
不需要回头动 Rhino —— payload 里一直留着原始顶点。

### ⚠️ 先 dry-run 再推

大定义会直接把 SketchUp 打死。推之前先数一遍：

```python
ns = {'__name__': 'dry', 'GH_SU_AUTORUN': False}
exec(open(P, 'rb').read(), ns)
p = ns['build_payload']()
print(len(p['objects']), sum(len(o.get('faces') or []) for o in p['objects']))
```

实测一个 799 电池的屋顶定义：**2007 个对象 / 122 万面**。
这种情况必须先收窄（只推某几个电池、或用 `ROOT_OVERRIDE` + 过滤），否则不要推。

经验阈值：**单次推送 > 15 万面**就要考虑分段，> 30 万面 SketchUp 基本会卡死。

---

## 2. SU 原生材质

GH 的 Material 只带 RGB，落到 SU 里就是 `GHSyncMat_126_147_255` 这种纯色，不能出图。
现在材质可以直接指向 **.skp 里已有的材质**（贴图、透明度、颜色全带上）。

### 优先级（从高到低）

1. **SU 端手工指定的映射表** —— 存在根组 attribute `gh_sync/material_map`，`{"Preview": "铝板2|2500"}`
2. `payload.material.name` —— GH 指定的 SU 材质名
3. `payload.material.texture` —— 图片路径（临时材质 `GHSyncTex_*`）
4. `payload.material.color` —— 纯色兜底（`GHSyncMat_*`）

第 1 条最关键：**用户在 SU 里刷的材质，GH 再刷新也不会被冲掉**。

### 三种用法

**A. 在 SU 里直接刷**（最符合 SU 习惯）
选面/组用油漆桶刷成任意 SU 材质 → `扩展程序 > GH Sync > Remember SU Materials`。

**B. 菜单一键赋材质**
`扩展程序 > GH Sync > Apply SU Material to GH Groups...`，填材质名 + 贴图尺寸（mm，0=原尺寸）。

**C. GH 里写指令**
在 GH 画布放一个 Panel：

```
su:铝板2          # 默认材质
su:Preview=玻璃   # 按组件 NickName 指定
su:scale=1200     # 贴图边长 mm
```

也可以在 `gh_su_live.py` 顶部写死 `SU_MATERIAL` / `SU_MATERIAL_BY_NAME` / `SU_MATERIAL_SCALE`。

### 贴图尺寸

SU 材质库的贴图尺寸是**材质级共享属性**（铝板 1371mm、木纹 1500mm），直接改会污染别处。
给了 `scale` 时插件**派生副本** `GHSyncCopy2_<原名>_<尺寸>`（`Texture#write` 导图到 `%TEMP%` 再赋，
因为 `Material#texture=` 只吃路径，库材质的 `filename` 只是文件名）。

- 只传 `name` → 用原材质本体，零复制零污染。
- 传 `scale` → 独立材质，可单独缩放，原材质不动。
- `Texture#size=` 必须吃 `Length`（`3000.mm`），传裸数字会被当英寸（3000 → 76200mm）。

### API 坑

| 事 | 结论 |
|---|---|
| `Material#texture = other_texture` | 报 `ArgumentError: Texture filename or nil required`，只能给路径 |
| 库材质的 `texture.filename` | 只有文件名，不是磁盘路径 |
| 取回贴图 | `texture.write(tmp, true)` 可行 |
| 复制材质 | 没有 `add_copy`，要 `materials.add(name)` + 手动搬 texture/alpha |
| 组材质 vs 面材质 | 面材质为 `inherit` 时改组材质即可整组换，不必逐面刷 |

---

## 3. SU 选区 → GH

### 数据流

```
SU 选区 ──点「推送选区」按钮──▶ selection_push.rb（默认手动；开「监听 开」才 0.35s 自动跟随）
                            ├ 递归展开组/组件，transformation 逐层累乘
                            ├ 面：英寸 → 毫米，n-gon → 耳切三角化
                            ├ 线：端点 0.1mm 焊接 → 串成折线（分支处断开）
                            ├ 按「对象 + 材质」分桶 + 顶点焊接（0.1mm）
                            └ 原子写 ~/gh_sync_selection.json
                                          │ WinForms Timer 每 0.2s 查 mtime
                            su_to_gh.py（Rhino 内 Python）
                            ├ 应用坐标校准（第 4 节）
                            ├ 按 su_uid 增量更新图层 SU_Selection（同 uid 替换，其它保留）
                            ├ 面 → Mesh，线 → PolylineCurve（同一个对象都建）
                            ├ 异步 NewSolution 让 GH 重新求解
                            └ 对象不在视野内时 ZoomBoundingBox
```

> **SU → Rhino 默认是手动推送**：选中物体不会自动过去（避免误点误推），在 SketchUp 里点工具栏「推送选区」（或菜单 Push Selection to GH）才会导出。旧的可选自动跟随仍保留在「监听 开 / 监听 关」按钮里，默认关；启动脚本不再自动 `start_watch`。

### 只选线也能同步

两条规则，避免线面重复：

| 场景 | 行为 |
|---|---|
| 直接选中边（`Sketchup::Edge`） | **全部导出**，即使是隐藏线，也不管它是否贴着面 |
| 选中组/组件，递归进去的边 | 只导出**可见的线框边**（`edge.faces.empty?`），面自身的边界不重复导出 |

实现要点：

- 选中的散线会**合并成一个对象** `Edges`，不是每条边一个对象——否则选 400 条线，Rhino 里就是 400 个 `Edge_n`。
- 端点按 0.1mm 焊接后**串成折线**：一个矩形 = 5 个点（首尾重合 + `closed: true`），一段圆弧 = 一条连续折线。
- 遇到度数 ≠ 2 的节点就断开，所以分支/交叉线不会被硬拼成一条。
- 上限 `MAX_EDGES = 200_000`，超了置 `truncated` 并只推前面的部分。
- 面 + 线混选（组里既有面又有线框）时，同一个 Rhino 对象会同时拿到 `Mesh` 和 `PolylineCurve`。

payload 里每条线长这样（毫米，已转世界坐标）：

```json
{ "name": "Edges", "kind": "edges", "faces": [], "vertices": [],
  "curves": [ { "closed": true, "points": [[x,y,z], ...] } ] }
```

Rhino 侧用 `PolylineCurve` 落地；一个对象里有多个不连通段时命名为 `名字_c1`、`名字_c2`。

### 组和组件怎么识别（SU 组 → Rhino 组，SU 组件 → Rhino 块）

每个选中的顶层对象导出一棵层级节点树，**SU 的组与组件在 Rhino 里各有对应，不再拍平**：

- **组（Group）→ Rhino 组（Group）**：组自己的几何（按材质拆 part）落在 `SU_Selection` 图层；整个子树创建的对象都 `AddToGroup` 进同名 Rhino 组。嵌套组利用 Rhino「一个对象可同时属于多个组」自然形成嵌套成员关系。组带 UserString `su_group_uid`，重复推送复用同一组（重名或名字被占用时自动 `_2`）。
- **组件实例（ComponentInstance）→ Rhino 块（Block）**：每个 SU 组件**定义**（键为 `definition.persistent_id`）对应一个 Rhino 块定义 `InstanceDefinition`，定义内几何保持 SketchUp 本地 mm 坐标；每个组件节点放一个块实例 `InstanceObject`，placement 来自节点 `transform` 矩阵（SketchUp `to_a` 列主序 16 值，mm）。同一组件定义的多个实例共享同一个块定义，多个组件节点各放一个实例。
- **嵌套**：组件里嵌组件 → Rhino 块定义内的嵌套块引用 `InstanceReferenceGeometry`；组件里的组按定义局部坐标并入该块定义几何。组里嵌组件 → 块实例按世界坐标放置并加入外层 Rhino 组。
- **对齐校准**：块定义几何不套校准；校准矩阵（平移 / 旋转 Z / 缩放）左乘到顶层块实例的 placement 上（`_align_transform() * placement`）；组与散件仍直接作用在世界坐标上。
- **块定义去重与增量**：块定义写 UserString `su_def_uid`（来源组件定义）和 `su_def_hash`（几何指纹）。重推时按 uid 找到原定义：指纹没变就只更新实例（移动 / 改名不重建块几何），几何变了才 `ModifyGeometry`；定义名可跟 SU 定义改名（不与他人重名时）。
- 对象命名 / UserString：Rhino 对象名 = 完整层级路径（如 `组#31/幕墙/窗_3`）；写 `su_path` / `su_kind` / `su_definition`，叶子与块实例写 `su_uid`（SU `persistent_id`）。块实例属性不覆盖颜色/材质，颜色随定义几何走；只有子节点没有自身几何的容器不产生空对象，层级由 Rhino 组和块引用来体现。
- 所有对象仍落在同一个 `SU_Selection` 图层，GhPython 的读法不变（Geometry Pipeline 也能直接引用）。**旧版扁平 payload**（组件节点没有 `transform`）仍按老逻辑把节点几何直接落到图层，兼容旧 SU 插件。
- **多次推送累积**：每个节点带 `uid`（SU `persistent_id`），Rhino 对象写 `su_uid`；新推送只删除/替换 uid 相同的旧对象（块实例同样重建），其余保留 —— 先选 A 再选 B，A 仍在；重新选中改过的 A，A 被更新而不影响 B。没有 uid 的旧版 payload 仍整层替换。`SuLinkClear` 清空全部累积对象。
- payload 结构：`objects: [{ name, kind, uid, definition, definition_uid, transform: [16 个数, 列主序 mm], parts: [{color, vertices, faces, curves}], children: [...] }]`，`stats` 增加 `groups / components / definitions`。
- 代价：对象数从「每个 part 一个对象」变为「组 / 块实例 / 散件节点」计数，但块定义内部的几何仍会进入 Rhino；实例极多的大场景推送与重建更慢。
- 分桶键仍必须是 `"#{name}|#{color}"` —— 只按颜色分桶会把所有同色对象并成一个网格。

### Rhino 块 / 组 → SketchUp 组件 / 组

`rhino_to_su.py` 与 `gh_su_live.py` 的 payload 现在也带 `definitions`：

- Rhino **组**（对象 `GetGroupList()` 的第一个未删除组）→ payload `{'type':'group', ...}` → SU 组。嵌套/交叉组目前只取首个所属组，不逐层还原。
- Rhino **块实例** → payload `{'type':'block','definition':键,'transform':矩阵}`；块定义内容单独放在 `definitions[键] = {name, objects}`，按块定义 Id 去重。嵌套块在定义里递归成 `block` 对象。
- SU 侧（`server.rb`）按 `definitions` 生成/复用组件定义：定义带 `gh_sync|rh_def = "<根组名>|<键>"` 标记，重复推送先 `entities.clear!` 再重建；块实例 `add_instance` 到对象/组/定义里，保留嵌套组件与块实例 placement；材质挂到定义内面与实例上，实例名与 `source_id` 照旧。
- 没有 `definitions` 的旧版 payload（纯 mesh/polyline/point）仍按原逻辑工作。

### GH 侧：用 GhPython 电池，不要用 Geometry Pipeline

`GH_GeometryPipeline` 必须有 proxy source，而 proxy **只由右键 `Set one Layer` 这个 UI 动作建立**。
脚本建的、手拖但只敲了 LayerFilter 字符串的，`ProxySourceCount` 都是 0、`VolatileData` 永远空，
`CreateProxySources()` / `RelinkProxySources()` / `CollectData()` 全救不回来。
即使绑好了，每次重建对象 GUID 都变，proxy 还会失效。

GhPython 电池直接读文档，GUID 无关：

```python
# GhPython（0 输入，1 输出 out，输出参数用 Param_Geometry）
import Rhino
doc = Rhino.RhinoDoc.ActiveDoc
objs = doc.Objects.FindByLayer('SU_Selection') if doc else None
out = [o.Geometry.Duplicate() for o in (objs or [])]
```

脚本建电池的关键步骤：`ZuiPythonComponent()` → 清掉默认 x/y 输入和 out/a 输出 →
`Params.RegisterOutputParam(Param_Geometry())` → `Params.OnParametersChanged()` →
设 `Code` → `AddObject`。输出参数名必须和脚本变量名一致。

### 防回环

带 `gh_sync/root` 属性的组（GH 推过去的）导出时被跳过（`gh_generated?` 沿 parent 上溯）。
选中 `GH_concept_model` 推送会得到 "no geometry"，不会把 GH 输出再喂回去。
`MAX_FACES = 1_000_000` 保护，超出时 payload 带 `stats.truncated = true`（`stats.faces` 是三角化后的三角面数，会比源面数大）。

### 材质一起进 Rhino（Rendered 不再白模）

- part 里除 `color`（RGB，给 Shaded 的 ObjectColor）外还带：`material`（SU 材质显示名）、`alpha`（0–255，`material.alpha*255`）、`texture`（贴图路径，可为 null）。
- SU 端把材质贴图导出到 `~/gh_sync_textures/<材质名>_<源文件名>_<宽>x<高>.<ext>`，每个材质只写一次（`tex.write(path, true)`）；内嵌在 .skm/.skp 里的贴图也能拿到。
- Rhino 端 `_material_index` 按 `(名字, R,G,B, alpha, 贴图路径)` 查找并复用 `Rhino.DocObjects.Material`（跨推送复用，材质表不会越推越多）：`DiffuseColor` + `Transparency = 1 - alpha/255` + `SetBitmapTexture`，然后 `attrs.MaterialIndex` + `MaterialSource = MaterialFromObject`。
- 旧版扁平的 payload 没有这些字段时，也会按 `color` 自动建一个 `SU_RRGGBB` 材质，不再是白模。
- 贴图注意：推过去的网格没有 UV，Rhino 渲染贴图可能按默认映射显示；材质名、颜色、透明度是准的。

---

## 4. 坐标对齐（换项目必做）

### 为什么会差

两个文件通常是**同一个项目的不同子模型**：Rhino 只画屋顶、SU 只画游客中心，各自覆盖总图的不同片区。
推过去落在"真空地"上不是 bug，是坐标本来就在那 —— 但用户看到的就是"位置全错"。

`SU → Rhino` 的坐标本身是忠实的（顶点包围盒逐位一致），所以修复方式是**加一层校准变换**，
而不是改导出逻辑。

校准支持 `scale → 绕世界 Z 旋转 → 平移`，存在 `~/gh_sync_align.json`，每次导入自动套用：

```json
{ "dx": 561324.17, "dy": 1156563.95, "dz": 16943.79, "rot": 0.0, "scale": 1.0,
  "source": "\\\\server\\...\\SU\\20261128改形态-0.skp" }
```

`source` 记的是**校准时那个 .skp 的路径**。换了模型还沿用旧偏移，几何会整体飞到几百米外，
而视口里看不出任何异常——所以先跑诊断：

```python
print(ns['doctor']())
```

```
SU push (raw model coords)   X 1902310-2127393  Y 717125-904321  Z 12111-47750
after current calibration    X 2463634-2688717  Y 1873689-2060885  Z 29054-64694
Rhino model (excluding layer) X 1771224-2179571  Y 645409-1008615  Z 5273-49563  [168 objects]
verdict: current calibration lands OUTSIDE the model
         but the raw coordinates already fit -> the offset is stale,
         run reset_align() (or re-run align_su.py)
```

- `overlaps the model` → 偏移可用
- `lands OUTSIDE` + `raw coordinates already fit` → 旧偏移过期，`ns['reset_align']()` 清零即可
- `lands OUTSIDE` + `raw coordinates do not fit either` → 两边坐标系真的不同，走下面的方式 A/B/C

### 轴网对位（前置：先发轴网，再发模型）

两侧有同一套轴网时，轴线交点就是现成的同名控制点对，比包围盒可靠得多，还能解出旋转与缩放。

**流程**：
1. SU：轴网线放在名字含 `轴网 / 轴线 / 軸線 / AXIS / GRID` 的 tag 或组/组件里（或直接选中），点工具栏「轴网对位」
   （菜单 **GH Sync → Export Grid for Alignment**）。`grid_push.rb` 只读边线（嵌套组/组件按世界变换 ×25.4 → mm），
   写 `~/gh_sync_grid.json`（`kind: "grid"`、`segments`、`source`），不改模型坐标。
2. Rhino：`su_to_gh.py` 监听发现新轴网文件 → `align_from_grid()`：
   - 本地轴网候选 = 选中的直线，否则**每个**图层名含 `轴网 / 轴线 / AXIS / GRID / gridline` 的图层各算一个候选
     （排除 `SU_Selection`、`SU_Grid`；`A-ANNO-AXIS`、`old grid` 都会被试，各自独立求解，不合并成一个乱网格）；
   - SU 导出按 z 标高拆成多个轴网平面分别求解（一个模型常同时带 -45 m 与 +5 m 两套轴网）；短于该方向最长轴 20% 的
     碎线（轴号圆圈、字、边框）丢弃；
   - 各自按最长方向簇求轴网主轴（斜着画的轴网也行），投影到轴网系、合并 2 mm 内重合轴线，得竖/横轴位置；
   - 两个方向各自对位置做「平移搜索」做**部分重叠匹配**（`_grid_match_1d`）：不要求轴数相等，公共轴对上即可，
     允许一侧多几根轴/另一侧只画一部分/混入重复轴线；0°/90°/180°/270° 四种转角都试
     （`_GRID_VARIANTS`，标签 0°/+90°/-90°/180°；frame 只定到 mod π，最终 rot 由拟合给出）；
   - 闭式最小二乘 2D 相似变换（平移 + 绕 Z 旋转 + 缩放；`|scale-1|≤2%` 按刚体重拟合），折算回世界坐标；`dz` 取匹配轴网平面的 z 差；
   - 多个候选（转角/周期错位/标高/图层）按 (覆盖 Rhino 模型 `_model_bbox` 比例, 覆盖本地轴网比例, 匹配交点数, -rms) 打分选最优；
   - 残差 RMS ≤ `GRID_RMS_TOL`(5 mm) 才写入 `~/gh_sync_align.json`（`method: "grid"`、`grid_rms`、`grid_max`、`grid_points`、
     `grid_variant`）；全部候选失败则报出最多配上的根数、不覆盖旧校准；结果同时写 `~/gh_sync_grid_result.json` 供 SU「校准」显示；
   - 成功后只画匹配标高上的长轴线（≥5 m、轴网方向）到 Rhino 图层 `SU_Grid`；失败时按原始坐标画；成功后 `reimport()` 重放最近选区。
3. 手动重跑：Rhino `SuLinkGrid`（`grid_align(use_selection=True)`）；看状态：`SuLinkAlign` / `print(ns['grid_status']())`。

**踩过的坑**：实际项目的 SU 轴网常整体斜着画（如主轴 112.5°）且离原点几十公里——所以不能假设轴网平行于世界 X/Y，
必须先定轴网自身主轴；`grid_push.rb` 按关键词收边时会连组内杂线一起收（莆田项目实测 4263 条线段，其中 2757 条是
轴号圆圈/斜线碎线，且同时含 z=-45 m 与 z=+5 m 两套轴网）——所以必须按 z 拆平面、丢短轴、用子集匹配，不能要求轴数一致。
莆田实测（Rhino `construction model.3dm`）：正确解为匹配 `A-ANNO-AXIS` 的 8×33 根公共轴（264 交点，rms 0.002 mm，
rot -22.522°，dz=5500），SU 轴网映射后 bbox x -134..337.5 m / y 142..465 m 正好罩住建筑（模型 bbox x -236..365 / y 0..458）；
遗留图层 `old grid`（15×42 根，9 m 等距）匹配失败被排除。

### 方式 A：锚到 Rhino 里选中的物体（精确）

1. SU 里选中要同步的对象（已推送过一次，Rhino 图层里有对应网格）
2. Rhino 里选中"它应该落在哪"的那个物体
3. 跑 `align_su.py`，或 `align_to_selected()`

锚点是**包围盒中心**。反复调用是幂等的（先反解当前校准再加增量）。
局限：只对平移可靠，两个模型有旋转时中心对齐不等于形体对齐。

### 方式 B：尺寸指纹自动匹配

```python
ns['auto_align'](tol=0.02)     # 2% 容差
```

拿 SU 选区的 (w,d,h) 在 Rhino 全模型里找同尺寸对象，**唯一命中才自动套用**；
多个并列时只返回候选，不乱动。实测 3310 个对象的文档遍历一轮 1–2 秒，可接受。
换项目时先试这个，命中就省事了；0 命中很正常（两个文件本来画的是不同东西）。

### 方式 C：用户手动对齐后反算（最实用）

用户嫌脚本绕，直接在 Rhino 里用 Move 把推过来的网格挪到位。这时**不要让他重做**，反算即可：

```python
import os, json
import Rhino
d = json.loads(open(os.path.join(os.path.expanduser('~'), 'gh_sync_selection.json'), 'rb').read().decode('utf-8'))
su = {}
for o in d['objects']:
    vs = o.get('vertices') or []
    if vs:
        su[o['name']] = (min(v[0] for v in vs), min(v[1] for v in vs), min(v[2] for v in vs))

doc = Rhino.RhinoDoc.ActiveDoc
lay = doc.Layers.Find('SU_Selection', True)
for o in doc.Objects:
    if o.Attributes.LayerIndex != lay: continue
    bb = o.Geometry.GetBoundingBox(True)
    if o.Attributes.Name in su:
        a = su[o.Attributes.Name]
        print(o.Attributes.Name, round(bb.Min.X-a[0], 2), round(bb.Min.Y-a[1], 2), round(bb.Min.Z-a[2], 2))
```

**判读标准**：所有对象的三个差值必须**完全相同**（spread = 0）。
只要有一个不同，说明不是整体平移（有旋转/缩放，或用户只挪了一部分），不能用单一偏移。
本次实测 14 个对象 spread = 0.0，直接取那组值写进 `gh_sync_align.json`。

写完必须验证：`reimport()` 后图层包围盒 == 手动移动后的包围盒，漂移 < 0.1mm 才算固化成功。

### 诊断坐标差异的标准流程

1. 比 SU payload 的 `bbox` 和 Rhino `SU_Selection` 的并集包围盒 —— **尺寸**一致吗？
   一致 = 只是平移；不一致 = 有缩放或旋转。
2. 尺寸一致但位置不同 → 算中心差，就是偏移量。
3. 尺寸都不一致 → 先怀疑单位（`.to_mm` 漏了，25.4 倍）和负索引破面。

> 注意：**不要用 `Sketchup::Group#bounds` 判断几何范围**。它会把组里未选中的嵌套实体算进去，
> 实测同一块几何 bounds 报 12548mm 宽、实际顶点只有 2595mm。永远用 payload 里的顶点 bbox。

---

## 5. 判断"破碎"是不是真的 bug

别靠眼睛看图，用拓扑指标。Rhino 侧：

```python
m = obj.Geometry
te = m.TopologyEdges
border = sum(1 for i in range(te.Count) if len(te.GetConnectedFaces(i)) < 2)
print('V=%d E=%d F=%d euler=%d closed=%s border=%d' % (
    m.Vertices.Count, te.Count, m.Faces.Count,
    m.Vertices.Count - te.Count + m.Faces.Count, m.IsClosed, border))
```

- 封闭实体基准：`euler=2`、`IsClosed=True`、`border=0`。
  实测 `组件#179`（26 面立柱）导出后 V=48 E=138 F=92 euler=2 closed=True border=0。
- SU 侧对照（判断源本身是否开放）：

```ruby
edges = ents.grep(Sketchup::Edge)
{faces: ents.grep(Sketchup::Face).size, edges: edges.size,
 border: edges.count { |e| e.faces.size != 2 }, hist: edges.map { |e| e.faces.size }.tally}
```

`组#7` 在 SU 里就是 `{2: 12, 1: 80, 0: 2}` —— 82 条边界边，源本身就是开放面片，
Rhino 忠实还原，不用修。

**结论：先对基准形状（封闭盒子/柱子）做拓扑测试**，过了才说明链路对；
大台阶、水面碎面片这类源本身开放的，border 边多是正常的。

---

## 6. 故障对照表

### SU → Rhino

| 症状 | 原因 | 处理 |
|---|---|---|
| Rhino 没动静 | 监听没注册 | exec `su_to_gh.py`，`summary()` 应打印 `layer=SU_Selection` |
| 反应慢十几秒，一动鼠标就停 | 用 `RhinoApp.Idle` 轮询，只在完全空闲触发（实测滞后 36s） | 换 `System.Windows.Forms.Timer`，timer 和 handler 都塞 `AppDomain.SetData` 防 GC |
| 数据到了但看不见 | 场地 2km，SU 对象在几百米外 | `frame_layer()`：8 角 `vp.IsVisible()` 全 false 才 `ZoomBoundingBox`（`RhinoViewport.WorldToScreen` 不存在） |
| 位置整体偏几百米 | 两个文件坐标系不同 | 第 4 节校准 |
| 换项目后位置更偏了 | 旧校准是上一个 .skp 配的，全局文件照旧套用 | `print(ns['doctor']())` 看 verdict；raw 已对得上就 `reset_align()` |
| SU 里明明有 `GHSyncSU::Server` 但没 `SelectionPush` | 扩展加载器只 require 了 `server.rb` | 自启脚本里 `start_push` 会补加载；手动就 `GHSyncSUAuto.start_push` |
| **面严重破碎、错位** | `mesh.polygons` 用**负索引**标记多边形最后一个顶点（`[-1,2,3]` 就是顶点 1/2/3），原样喂 Ruby 数组会从尾部取点 | `entry.to_i.abs`；0/1-based 用 `flatten.map(&:abs).min == 0` 判断。**"破面"头号原因** |
| **模型整体缩小 25.4 倍** | SU 内部坐标恒为英寸 | 全部 `.to_mm` |
| 尺寸对但发虚、细面塌陷 | 上一条漏了 → 0.1mm 焊接容差实际是 2.54mm | 同上；修完单位焊接精度才真等于 0.1mm |
| 面破碎但源正常 | n-gon 扇形三角化，凹多边形会翻折 | `triangulate()` 耳切：Newell 法线投影 2D → 统一 CCW → ear clipping |
| 图层一直是空的 | SU 侧没推 / payload 没变 | 看 `SelectionPush.status`；mtime 没变就不会导入 |
| 只选了线却提示 `no geometry in selection` | 线的父级是「整组都是隐藏线」的组，递归时按不可见跳过 | 直接选中这些边（直选的一定导出），或 `entity.hidden = false` |
| 大模型卡顿 | 选区面数太多 | 缩小选区；默认上限 100 万面 / 20 万线 |
| 组内物体位置错 | 变换没累乘 | `collect` 里 `inner = tr * entity.transformation` |
| 中文名在 Rhino 里变空 | json 给的是 UTF-8 字节串，赋给 .NET `Name` 静默变 None | `_text()` 里无条件 `value.decode('utf-8')` |
| 某个大组整个没进 Rhino | mesh 有退化面，`IsValid=False`，`AddMesh` 拒收 | `CombineIdentical` + `CullDegenerateFaces` |
| 面数明显偏少 | `PolygonMesh#polygon_at()` 在这个 SU 版本返回 nil | 改用 `mesh.polygons`（`min == 0` 判 1-based） |
| **推送后 Rhino 卡死几秒** | `NewSolution(True)` 同步解算整个 GH 定义（799 电池） | 改 `NewSolution(False)` 异步。任何 GH 文档都别用同步解算 |
| `TypeError: a bytes-like object is required` | 同一份 Python 既跑 IronPython 2 又跑 CPython 3 | 写文件用文本模式 `open(p,'w')`，别用 `'wb'` |
| 每次 reload 后监听器越来越多 | `start_watch` 没记 timer id，`stop_watch` 停不掉 | 记住 `@timer_id`，`stop_watch` 里 `UI.stop_timer` |

### GH → SU

| 症状 | 原因 | 处理 |
|---|---|---|
| 推过去一堆乱线 | 把上游构造曲线也当结果推了 | 检查 `_consumed_outputs`；确实要就开 `INCLUDE_CURVES` |
| 少几个面（5922 → 5883 这种） | `add_faces_from_mesh` 静默丢弃偏离平面 >0.05mm 的多边形；同组其它面还在，所以旧兜底不触发 | 导入器已按 `planar_tol` 预拆 + 面积验收重建；重跑 `import_payload` 就补齐 |
| 曲面只有边没有面 | 四边形扭曲，SU 丢弃非平面多边形 | 桥接按 `PLANAR_TOL` 拆三角；插件还有三角扇兜底 |
| 颜色是洋红/深紫 | 那是**背面**着色，不是材质错。GH 放样片是单面 | 要正反一致在 GH 里 `Flip`/`Reverse`，或加厚成实体 |
| 换了定义旧组还在 | 根组名不同，按设计保留 | 不要了手动删 |
| SU 里组没变 | SU 侧 mtime 没推进 / 插件没热重载 | `load server.rb` 后把 `@last_mtime` 置 nil 再 `check_file_update` |
| 拖滑块不更新 | 桥接未注册 | exec 一次脚本；或对电池 `ExpireSolution(True)` |
| `Errno 13 / 文件被占用` | SU 正在读、Rhino 同时替换文件 | `_publish()` 重试 12×12ms + 就地写兜底；SU 侧解析失败复位 mtime |
| SU 里变成"实体"而不是"片" | 网格自己补了端盖；GH 的 Extrude 本是开口管 | 不要加 cap 三角面 |

---

## 7. 工具入口速查

| 场景 | 调用 |
|---|---|
| 看 SU 有几个实例 | `list_sketchup_instances()` → `use_sketchup_instance(port=)` |
| SU 里跑 Ruby | `eval_ruby(code=...)`，结尾给显式表达式 + `.to_json` |
| Rhino 里跑 Python | `rhino_run_script(code=...)`（CPython 3，推荐）|
| 只推 GH 选中的电池 | 命令行 `SuLinkPush`（插件）或 `_-RunPythonScript "<项目>\gh_push_selected.py"` |
| 校准 | 命令行 `SuLinkAlign`（插件）或 `_-RunPythonScript "<项目>\align_su.py"` |
| 健康检查 | Rhino: `SuLinkStatus`；SU: `GHSyncSUAuto.status` |
| 坐标诊断 | Rhino: `ns['doctor']()` —— 判断偏移是否过期 |
| 装插件 | `dotnet build` + `install.bat`（Rhino）/ `python scripts/install.py --target "<项目>"`（SU）|

> `execute_rhinoscript_python_code`（IronPython）在大 GH 定义下容易超时，
> 优先用 `rhino_run_script`。

---

## 8. 已知限制

- 一个对象一个材质；同一网格内按面上色不支持（要在 GH 里拆成多个 Preview）。
- 导入后的面数可能**多于** payload：落差 >0.05mm 的多边形被拆成两个三角（实例 5922 → 5961）。
  面数对不上先比面积，别按数量判错。
- 贴图 UV 用 SU 默认投影，曲面/斜面会拉伸；没做 `face.position_material` 逐面 UV。
- 面朝向沿用 Rhino 网格绕向，SU 不额外统一（背面着色属正常现象）。
- 曲线/边：支持，但**只导出折线**（`PolylineCurve`），圆弧/贝塞尔在 SU 里就已离散成边，没有还原成真圆/真弧。
- 组内的隐藏线不导出（看不见的东西不推），直接选中的隐藏边例外。
- SU → Rhino **默认手动推送**（点「推送选区」），启动时不开启选区监听；可选「监听 开」靠 0.35s 轮询自动跟随，连续拖拽会重复推，默认关。
- 坐标校准：轴网对位可解平移 + 绕 Z 旋转 + 缩放（闭式最小二乘，无 SVD）；单点/包围盒方式仍只解平移。
  轴网对位允许两侧轴数不等/部分重叠（平移匹配公共轴），SU 多标高自动按 z 拆平面，短碎线自动丢弃；
  两组轴线须互相垂直；斜轴网可解，Z 取匹配轴网平面的 z 差；Rhino 多个轴网关键词图层逐个试、按覆盖模型/本地轴网打分选优。
- 校准只有**一份** `~/gh_sync_align.json`（不是每项目一份）。换项目靠 `doctor()` 和 `source` 字段提示，
  不会自动切换；一个项目校完换另一个项目，记得先 `reset_align()` 或重跑 `align_su.py`。
- `gh_su_live` 仍是「每次 exec 注册」，没有固化进 GhPython 电池的 .gh 里。
- ~~Rhino 重启后监听不会自己回来~~ → 已由 `rhino_plugin/GhSuLink.rhp` 解决（见 0.2）。
  没装插件时仍要手动重跑 `su_to_gh.py`。

---

## 文件清单

| 路径 | 作用 |
|---|---|
| `scripts/install.py` | **一键安装 / 自检**（`--target`、`--check`、`--su-plugins`）|
| `scripts/su_plugin/` | SU 插件源文件，install.py 从这里拷 |
| `scripts/su_to_gh.py` | Rhino 侧监听 + 图层重建 + 坐标校准 |
| `scripts/align_su.py` | 一键对齐入口 |
| `scripts/gh_su_live.py` | GH → SU 通用桥接 |
| `scripts/gh_push_selected.py` | 只推 GH 里选中的电池（一次性，不注册监听）|
| `scripts/rhino_to_su.py` | Rhino → SU：推选中的 Rhino 文档物体（一次性 / live）|
| `rhino_plugin/` | Rhino 插件 `GhSuLink.rhp` 源码 + `install.bat` / `uninstall.bat` |
| `~/gh_sync_selection.json` | SU → Rhino 的唯一交接面 |
| `~/gh_sync_grid.json` | 轴网对位：SU 导出的轴网线段 |
| `~/gh_sync_grid_result.json` | 轴网对位：Rhino 写回的结果（RMS/变换/成败），SU 侧读取 |
| `~/gh_sync_align.json` | 坐标校准（每个项目一份，全局生效）|
| `~/gh_sync_payload.json` | GH / Rhino → SU 的交接面 |

`scripts/su_plugin/` 的落位（install.py 自动完成）：

```
<Plugins>/gh_sync_su.rb                 扩展注册
<Plugins>/zz_gh_sync_autostart.rb       静默自启（文件 watcher + 选区 watcher）
<Plugins>/gh_sync_su/main.rb            菜单入口
<Plugins>/gh_sync_su/server.rb          GH → SU 导入器
<Plugins>/gh_sync_su/selection_push.rb  SU → Rhino 导出器
<Plugins>/gh_sync_su/toolbar.rb         GhSuLink 工具栏（9 个图标按钮）
<Plugins>/gh_sync_su/grid_push.rb       轴网导出（轴网对位前置）
<Plugins>/gh_sync_su/icons/*.svg        工具栏图标（status / align / grid / ... 共 9 个）
```

SketchUp 插件根目录：`%APPDATA%\SketchUp\SketchUp 2026\SketchUp\Plugins\`（macOS 在 `~/Library/Application Support/`）。
