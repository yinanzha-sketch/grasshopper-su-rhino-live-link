# SketchUp 侧插件

三个 `.rb` + 一个子文件夹，装进 SketchUp 后**自动启动**两个 watcher，不需要菜单操作。

| 文件 | 作用 |
|---|---|
| `gh_sync_su.rb` | 扩展注册入口 |
| `zz_gh_sync_autostart.rb` | 静默自启：同时拉起文件 watcher（GH→SU）和选区 watcher（SU→GH） |
| `gh_sync_su/main.rb` | 菜单入口（Extensions → GH Sync） |
| `gh_sync_su/server.rb` | GH / Rhino → SU 导入器：读 payload、按 `root` 建组、材质映射、拆面修面 |
| `gh_sync_su/selection_push.rb` | SU → Rhino 导出器：轮询选区、递归展开组/组件、写 json |
| `install.bat` | 一键拷到 `%APPDATA%\SketchUp\SketchUp 2026\SketchUp\Plugins\` |

## 安装

关掉 SketchUp → 双击 `install.bat` → 重开 SketchUp。

验证（Ruby 控制台）：

```ruby
GHSyncSUAuto.status
# => {server: true, push: true, watch: {watching: true, pushes: N}, auto_started: true}
```

## 菜单

**Extensions → GH Sync**

| 菜单项 | 作用 |
|---|---|
| Start / Stop File Watch | 起停 GH / Rhino → SU 文件监听 |
| Import Now | 立刻导入一次 |
| Push Selection to GH | 立刻把当前选区推去 Rhino |
| Watch Selection → GH | 开关选区自动推送 |
| Remember SU Materials | 记住手工刷的材质，GH 刷新后不被冲掉 |
| Apply SU Material to GH Groups... | 给 GH 生成的组套 SU 原生材质（含贴图尺寸） |
| List SU Materials | 列出模型里的材质名 |
| Show Sync File Path | 显示交接文件路径 |

## 为什么需要 `zz_gh_sync_autostart.rb`

SketchUp 2026 有时不会把扩展登记进 `Sketchup.extensions`，而扩展加载器可能只 `require` 了
`server.rb`，导致 `SelectionPush` 根本没定义——SU → Rhino 静默失效且不报错。
这个文件在启动时主动补加载并 `start_watch(true)`。

## 注意

- 同一台机器开多个 SketchUp 实例时，**每个实例写同一个交接文件**，会互相污染。
  不需要的那个窗口用 `GHSyncSUAuto.stop` 暂停。
- 从 SU 选中的是 `GH_*` 组时会被识别为回环并跳过（不推回 Rhino）。
