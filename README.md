# 关闭守护 · QGIS Close Guard

一个很小的 QGIS 3 插件，用来解决 **Windows 上 QGIS 点击关闭按钮后界面卡死、进程不退出** 的问题。

它不去修 QGIS 的退出死锁本身，而是把退出流程从 QGIS 手里接管过来：拦截关闭事件 → 可选保存项目 → 由独立的外部进程 `taskkill /F /T` 清理整棵进程树 → 主进程 `os._exit` 立即结束。因为完全绕开了 QGIS 自己的退出序列（`QSettings` 写入、插件 `unload()`、数据源关闭），所以不会再卡在退出过程中。

> 适用于「关闭时卡住、只能去任务管理器结束进程」的场景。它是逃生通道，不是崩溃修复。

**English documentation: [README_EN.md](README_EN.md)**

---

## 特性

- 关闭按钮被接管：先问，再退，不再白屏卡死。
- 有未保存修改时三选一：**保存并退出** / **强制退出** / **取消**。
- 保存失败（例如项目还没另存过、没有写权限）会二次确认，避免误丢数据。
- 菜单 **插件 → 关闭守护** 提供「立即强制退出」和「设置…」。
- 设置项可切换为「不提示，直接强制退出全部进程」，适合无人值守、批量跑脚本的机器。
- PyQt5 / PyQt6 双兼容（QGIS 3.22 ～ 3.4x 均可加载），单文件实现，无第三方依赖。

## 环境要求

| 项目 | 要求 |
| --- | --- |
| 操作系统 | **仅 Windows**（依赖 `taskkill.exe` 与 `powershell.exe`） |
| QGIS | 3.22 及以上（PyQt5 或 PyQt6 均可） |
| Python | 使用 QGIS 自带解释器，无需另行安装 |

Linux / macOS 上加载后关闭事件会被正常放行（插件不生效），不会破坏原有退出流程。

## 安装

### 方式一：从 ZIP 安装（推荐）

1. 在仓库右侧 **Releases** 页面下载附件 `qgis_close_guard-1.0.0.zip`（发布时请上传该文件）。
2. QGIS → **插件 → 管理并安装插件 → 从 ZIP 安装**，选中该 zip。
3. 安装后勾选启用「关闭守护」。

> 手动安装时，把 zip 里的 `qgis_close_guard` 整个文件夹解压到用户插件目录：
> `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\`
> 目录结构必须形如 `...\python\plugins\qgis_close_guard\metadata.txt`。

### 方式二：源码

```powershell
git clone https://github.com/JJJuines/qgis-close-guard.git
Copy-Item .\qgis-close-guard\qgis_close_guard `
  "$env:APPDATA\QGIS\QGIS3\profiles\default\python\plugins\" -Recurse
```

重启 QGIS，在插件管理器中启用。

> 若仓库克隆在别处，请把上面 `Copy-Item` 的源路径换成你本地的 `qgis_close_guard` 目录。

## 使用

点击 QGIS 主窗口的关闭按钮：

- **项目有未保存修改** → 弹出对话框：
  - `保存并退出`：先 `write()` 保存当前项目，成功后强制结束 QGIS 及全部子进程；
  - `强制退出`：直接结束，未保存内容丢失；
  - `取消`：什么都不做，继续用。
- **项目没有未保存修改**（或已在设置中关闭提示）→ 直接强制退出。

菜单 **插件 → 关闭守护**：

- `立即强制退出`：确认后马上结束 QGIS 及全部子进程，等同任务管理器的「结束进程树」。
- `设置…`：选择「先提示保存项目，再强制退出（推荐）」或「不提示，直接强制退出全部进程」。

设置保存在 `QSettings("Juines", "CloseGuard")`，Windows 下即注册表
`HKEY_CURRENT_USER\Software\Juines\CloseGuard`，项名 `prompt_save`。

## 工作原理

```text
点击关闭按钮
      │
      ▼
QEvent.Close 到达主窗口
      │
      ▼
CloseFilter.eventFilter()：event.ignore() 吞掉事件，QTimer 转去 handle_close_request()
      │
      ├─ 无需提示 ────────────────┐
      │                           │
      └─ 有未保存修改 → 询问 ──┬── 保存并退出 → QgsProject.write()
                               ├── 强制退出 ─┐
                               └── 取消 → 返回，不退出
                                             │
                                             ▼
                         spawn_tree_kill(pid)：启动独立 PowerShell
                         （CREATE_NO_WINDOW，延时 2 秒后 taskkill /F /T）
                                             │
                                             ▼
                                   os._exit(0) 主进程立即终止
```

关键点：

1. **外部进程清理**：`taskkill` 由另一个进程在延时后执行，即使 QGIS 主进程已经死锁或无响应，清理动作照样能完成。
2. **`os._exit(0)` 跳过清理**：不触发 `atexit`、不写 `QSettings`、不调用插件 `unload()`，这正是卡死通常发生的地方。
3. **延时 2 秒**：留给主进程自然退出的窗口；若主进程已被 `os._exit` 结束，`taskkill` 对已消失的 PID 只是静默失败。

## 风险与限制

请在使用前读完这一段。

- **会丢数据**：强制退出杀掉整棵进程树，未保存的编辑、正在运行的处理算法结果都会丢。默认配置下只在有未保存修改时才询问，请保持「先提示保存」的默认设置。
- **杀的是整棵树**：`/T` 会连同 QGIS 启动的所有子进程一起结束。如果从 QGIS 里（如 Processing 的 `python.exe`、外部脚本、渲染子进程）拉起了长任务，它们同样会被终止。
- **不修复根因**：卡死的成因（网络数据源超时、插件 `unload()` 阻塞、`QSettings` 同步锁等）仍在。若你希望 QGIS 能优雅退出，应排查具体的插件或数据源。
- **不覆盖所有退出路径**：只拦截主窗口的关闭事件。Windows 关机/注销、`任务管理器 → 结束任务`、命令行 `qgis --noplugins` 等路径不经过本插件。
- **仅 Windows**：非 Windows 平台不启用。

## 目录结构

```text
qgis-close-guard/
├── qgis_close_guard/          # 插件本体，整个目录即安装单元
│   ├── __init__.py            # classFactory 入口
│   ├── close_guard.py         # 全部逻辑：事件拦截、询问、外部清理、菜单与设置
│   └── metadata.txt           # QGIS 插件元数据（名称、版本、最低 QGIS 版本）
├── .gitignore
├── LICENSE
├── README.md                  # 中文说明
└── README_EN.md               # English documentation
```

## 开发与调试

- 修改后在 QGIS 中「插件 → 重新加载插件」或「插件 → 插件管理器 → 关闭再启用」即可生效，不必重启 QGIS。
- 想临时关闭本插件而不卸载，可在插件管理器取消勾选「关闭守护」。
- 调试时建议先在 **无未保存修改的项目** 上测试退出路径，再测「保存并退出」。

## 常见问题

**Q：点了关闭还是一样卡死？**
先确认插件已启用（插件管理器里「关闭守护」为勾选状态），并查看 QGIS 菜单「插件」下是否出现「关闭守护」。若同名插件被多个副本安装，可能加载到旧版本。

**Q：能不能不弹窗、静默退出？**
可以，`插件 → 关闭守护 → 设置…` 选「不提示，直接强制退出全部进程」。但这意味着任何未保存修改都不会再被提醒。

**Q：为什么一定要外部进程？**
因为死锁常常发生在主线程的退出序列里，主线程自己已经没有能力再执行「清理」代码；只有与之解耦的独立进程才可靠。

**Q：会写坏项目文件吗？**
`保存并退出` 只调用 QGIS 自己的 `QgsProject.write()`，不自行改写文件内容。写入失败会二次确认，不会静默丢弃。

## 许可证

[MIT](LICENSE)。可自由使用、修改、再分发，请保留版权声明。

## 免责声明

本插件通过强制终止进程实现快速退出，属于「兜底手段」。使用前请自行备份重要工程，并确认所选择的退出方式符合你的数据安全要求。作者不对因强制退出导致的数据丢失承担责任。

> AI生成
