# Python 桥接脚本

这五个脚本是联动的实际干活部分。**装了 `GhSuLink.rhp` 之后，前四个已被内嵌进插件、
自动运行，这里的文件是源码与备用。**

| 脚本 | 方向 | 作用 |
|---|---|---|
| `su_to_gh.py` | SU → Rhino | 轮询 `~/gh_sync_selection.json`，重建 `SU_Selection` 图层，套用坐标校准 |
| `gh_su_live.py` | GH → SU | 注册 GH `SolutionEnd`，把当前预览写成 `~/gh_sync_payload.json` |
| `gh_push_selected.py` | GH → SU | 一次性只推画布上选中的电池，不注册监听 |
| `rhino_to_su.py` | Rhino → SU | 一次性把 Rhino 选中的 Brep / 网格 / 曲线 / 点 / 块写成 `RH_Selection` payload |
| `align_su.py` | 工具 | 坐标校准入口（锚 Rhino 选中物体 / 自动匹配尺寸） |

仓库根的 `install.py` 可以把这五个脚本（连同 SketchUp 插件）一起装到指定项目目录。

## 什么时候需要手动跑

插件没装、插件加载失败、或者想调试某一环时：

```
_-RunPythonScript "<本目录>\su_to_gh.py"          # 挂 SU→Rhino 监听
_-RunPythonScript "<本目录>\gh_push_selected.py"  # 推 GH 选中电池
_-RunPythonScript "<本目录>\rhino_to_su.py"       # 推 Rhino 选中物体（等价 SuLinkRhino）
_-RunPythonScript "<本目录>\align_su.py"          # 校准坐标
```

`gh_su_live.py` 不要直接整个跑：那会推**全量**，多电池定义会卡死 Rhino。
要用就用 `SuLinkLive` 命令（它会跳过首帧全量写）。

## 交接文件

| 文件 | 方向 | 说明 |
|---|---|---|
| `~/gh_sync_selection.json` | SU → Rhino | SU 导出的选区几何 |
| `~/gh_sync_payload.json` | GH / Rhino → SU | GH 预览几何或 Rhino 选区几何（带 `root` 组名） |
| `~/gh_sync_align.json` | 全局 | 坐标校准，只有一份，跨项目共用 |

## 单位与容差

- SU 内部坐标恒为英寸，脚本里所有顶点都 `.to_mm()` 过
- 顶点焊接容差 0.1mm
- SU 平面容差 0.05mm：偏差超限的多边形要被拆三角，否则 SU 会静默丢面

## 兼容性

脚本同时兼容 Rhino 8 的 IronPython 2.7（`_-RunPythonScript`）和 CPython 3
（`rhino_run_script`）。写新代码时注意：文件读写用文本模式、别用 `os.replace`。
