# 圆形渐变立面（facade-gradient）

这是 2026-11-19 第一次跑通 GH → SU 实时联动的案例素材，从原任务文件夹 `WorkBuddy/2026-11-19-16-11-41/` 归档而来。

| 文件 | 说明 |
|---|---|
| `facade_circular_gradient.gh` / `.ghx` | Grasshopper 定义（圆形渐变立面） |
| `facade.skp` / `facade.skpbak` | 对应的 SketchUp 模型及其备份（受 `.gitignore` 忽略，仅本地保留） |
| `facade_view.png` / `su_facade.png` / `su_concept_gh.png` | 过程截图 |
| `legacy/gh_su_bridge.py` | 最早的 GH → SU 桥接，写死「facade」画布与解析式圆柱；已被 `bridge/gh_su_live.py` 取代 |
| `legacy/su_push_component.py` | 早期 GhPython 电池脚本，路径写死旧任务目录；仅作历史参考，勿直接使用 |

> 现行可用脚本在 `bridge/`，坐标校准在 `bridge/align_su.py`。
> 原 `GH-SU联动手册.md` / `GH-SU联动开发记录.md` 已分别并入 `docs/manual.md`、`docs/development-log.md`，此处不再重复。
