# SketchUp 侧插件

三个 `.rb` + 一个子文件夹，装进 SketchUp 后**自动启动**两个 watcher，不需要菜单操作。

| 文件 | 作用 |
|---|---|
| `gh_sync_su.rb` | 扩展注册入口 |
| `zz_gh_sync_autostart.rb` | 静默自启：同时拉起文件 watcher（GH→SU）和选区 watcher（SU→GH） |
| `gh_sync_su/main.rb` | 菜单与工具栏入口（Extensions → GH Sync） |
| `gh_sync_su/server.rb` | GH / Rhino → SU 导入器：读 payload、按 `root` 建组、**块定义 → SU 组件定义/实例、组 → SU 组**、材质映射、拆面修面 |
| `gh_sync_su/selection_push.rb` | SU → Rhino 导出器：轮询选区、递归导出层级（组带路径、组件带 `definition_uid` + `transform`）、写 json |
| `gh_sync_su/grid_push.rb` | 轴网对位前置：收集轴网线（图层名/组名含 轴网/AXIS/GRID 或当前选区）写 `~/gh_sync_grid.json`，只读模型；读 Rhino 写回的 `~/gh_sync_grid_result.json` 生成报告 |
| `gh_sync_su/toolbar.rb` | `GhSuLink` 工具栏：9 个带图标的按钮，与 Rhino 工具栏一一对应 |
| `gh_sync_su/icons/*.svg` | 工具栏图标（24px SVG，由 `rhino-plugin/tools/IconGen` 生成） |
| `install.bat` | 一键拷到本机最新版 SketchUp 的用户 Plugins 目录（自动识别 2025 / 2026，含 icons） |

## 安装

关掉 SketchUp → 双击 `install.bat` → 重开 SketchUp。

验证（Ruby 控制台）：

```ruby
GHSyncSUAuto.status
# => {server: true, push: true, toolbar: true, watch: {watching: true, pushes: N}, auto_started: true}
```

## GhSuLink 工具栏

与 Rhino 插件同一套 9 个图标、同一顺序，每个按钮接 SketchUp 侧的对应动作：

| 图标 | 按钮 | SketchUp 侧动作 |
|---|---|---|
| 状态 | 状态 | 弹窗显示 SU 侧状态：文件监听开/关、选区监听与推送次数、校准摘要（并打印到 Ruby Console）|
| 校准 | 校准 | 读 `~/gh_sync_align.json` 显示 dx/dy/dz/rot/scale 与来源 `.skp`，与当前模型不符时警示过期；重校仍在 Rhino 用 `SuLinkAlign` / `align_su.py`；底部附轴网对位结果 |
| 网格 + 点 | 轴网对位 | **先发轴网去 Rhino**：导出轴网线到 `~/gh_sync_grid.json`；Rhino 自动与本地轴网比对、算出平移+绕 Z 旋转+缩放并写入校准，再把 SU 轴网按解出的位置画到 `SU_Grid` 图层供对照 |
| 立方体→箭头 | Rhino → SU | 立即导入最近一次推送（Import Now）|
| 网格→箭头 | GH → SU | 开关 GH / Rhino → SU 文件监听（关掉后新推送不再自动导入）|
| 循环 + 立方体 | 推送选区 | 把当前选区一次性推去 Rhino 图层 `SU_Selection` |
| 循环 + 网格 | 材质记忆 | Remember SU Materials：记住手工刷的 SU 材质映射 |
| 播放 | 监听 开 | 启动 SU → Rhino 选区监听（选区变化自动推）|
| 停止 | 监听 关 | 停止 SU → Rhino 选区监听 |

- 图标是 24px SVG（`gh_sync_su/icons/<icon_key>.svg`），由 `rhino-plugin/tools/IconGen` 从
  Rhino RUI 的同一套图元导出：
  `dotnet run --project tools/IconGen -- dist/GhSuLink.rui --su-icons "..\sketchup-plugin\gh_sync_su\icons"`。
  改图标只改 IconGen，重新生成两边的产物，别手改 SVG。
- 首次加载自动显示；之后记住你上次拖放的位置，隐藏后不会强制再弹。

## 菜单

**Extensions → GH Sync**

| 菜单项 | 作用 |
|---|---|
| Start / Stop File Watch | 起停 GH / Rhino → SU 文件监听 |
| Import Now | 立刻导入一次 |
| Push Selection to GH | 立刻把当前选区推去 Rhino（默认靠它手动推）|
| Watch Selection → GH | 开关选区自动跟随（默认关）|
| Export Grid for Alignment | 轴网对位前置：导出轴网线，触发 Rhino 与本地轴网比对 |
| Show Grid Alignment Result | 显示最近一次轴网对位结果（RMS / 变换 / 成败）|
| Remember SU Materials | 记住手工刷的材质，GH 刷新后不被冲掉 |
| Apply SU Material to GH Groups... | 给 GH 生成的组套 SU 原生材质（含贴图尺寸） |
| List SU Materials | 列出模型里的材质名 |
| Show Sync File Path | 显示交接文件路径 |

## 为什么需要 `zz_gh_sync_autostart.rb`

SketchUp 2026 有时不会把扩展登记进 `Sketchup.extensions`，而扩展加载器可能只 `require` 了
`server.rb`，导致 `SelectionPush` 根本没定义——SU → Rhino 静默失效且不报错。
这个文件在启动时主动补加载 `selection_push.rb`（**不** `start_watch`）并补加载 `toolbar.rb` 把工具栏挂出来。
SU → Rhino 默认是手动推送：点工具栏「推送选区」才导出；自动跟随仍可用「监听 开 / 监听 关」手动开启。

## 注意

- 工具栏的「GH → SU」按钮关掉的是自动导入的文件监听（`GHSyncSUAuto.stop_file_watch`），
  点「Rhino → SU」仍可手动导入一次；旧菜单 `Start / Stop File Watch` 走的是 `Server` 自己的计时器，两者状态分开，正常工作只用工具栏或自启即可。

- 同一台机器开多个 SketchUp 实例时，**每个实例写同一个交接文件**，会互相污染。
  不需要的那个窗口用 `GHSyncSUAuto.stop` 暂停。
- 从 SU 选中的是 `GH_*` 组时会被识别为回环并跳过（不推回 Rhino）。
