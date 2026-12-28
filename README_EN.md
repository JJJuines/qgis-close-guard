# QGIS Close Guard

**中文说明：[README.md](README.md)**

A minimal QGIS 3 plugin that fixes the classic problem on Windows: **you click QGIS's close button, the window hangs, and the process refuses to die**.

It does not try to repair QGIS's exit deadlock. Instead, it takes the exit flow out of QGIS's hands: intercept the close event → optionally save the project → have a detached external process clean up the entire process tree with `taskkill /F /T` → and terminate the main process immediately with `os._exit`. Because QGIS's own shutdown sequence (writing `QSettings`, unloading plugins, closing data sources) is bypassed entirely, the hang never gets a chance to happen.

> Meant for the "QGIS freezes on exit and I have to kill it from Task Manager" situation. It is an escape hatch, not a crash fix.

---

## Features

- Takes over the close button: ask first, exit after — no more white-frozen windows.
- Three choices when there are unsaved changes: **Save & Exit** / **Force Exit** / **Cancel**.
- If saving fails (e.g. the project has never been given a file name, or the location is read-only), you get a second confirmation so data isn't silently lost.
- Menu **Plugins → Close Guard** provides “Force Exit Now” and “Settings…”.
- A setting lets you switch to “don't ask, just kill every process” — handy for unattended or scripted machines.
- Compatible with both PyQt5 and PyQt6 (loads on QGIS 3.22 – 3.4x); a single-file implementation with no third-party dependencies.

## Requirements

| Item | Requirement |
| --- | --- |
| OS | **Windows only** (relies on `taskkill.exe` and `powershell.exe`) |
| QGIS | 3.22 or newer (PyQt5 or PyQt6 both work) |
| Python | Uses the interpreter bundled with QGIS; nothing else to install |

On Linux / macOS the plugin loads but lets close events through unchanged, so the normal exit flow is untouched.

## Installation

### Option 1: install from ZIP (recommended)

1. Download `qgis_close_guard-1.0.0.zip` from the repository's **Releases** page (attach this file when publishing).
2. In QGIS: **Plugins → Manage and Install Plugins → Install from ZIP**, select the file.
3. Enable “Close Guard” once installation finishes.

> For a manual install, extract the `qgis_close_guard` folder from the zip into your plugin directory:
> `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\`
> The layout must read `...\python\plugins\qgis_close_guard\metadata.txt`.

### Option 2: from source

```powershell
git clone https://github.com/JJJuines/qgis-close-guard.git
Copy-Item .\qgis-close-guard\qgis_close_guard `
  "$env:APPDATA\QGIS\QGIS3\profiles\default\python\plugins\" -Recurse
```

Restart QGIS and enable the plugin in the plugin manager.

## Usage

Click the close button of the QGIS main window:

- **The project has unsaved changes** → a dialog appears:
  - `Save & Exit`: saves the current project with `write()`, then force-terminates QGIS and every child process;
  - `Force Exit`: terminates immediately; unsaved work is lost;
  - `Cancel`: nothing happens; keep working.
- **Nothing unsaved** (or the prompt is disabled in settings) → the process tree is terminated at once.

Menu **Plugins → Close Guard**:

- `Force Exit Now`: after confirmation, kills QGIS and its whole child-process tree — the equivalent of Task Manager's “End process tree”.
- `Settings…`: choose between “Prompt to save the project first, then force exit (recommended)” and “Don't ask, just kill all processes”.

Settings are stored under `QSettings("Juines", "CloseGuard")`; on Windows that is the registry key
`HKEY_CURRENT_USER\Software\Juines\CloseGuard`, value name `prompt_save`.

## How it works

```text
Click the close button
      │
      ▼
QEvent.Close reaches the main window
      │
      ▼
CloseFilter.eventFilter(): event.ignore() swallows the event; QTimer hands over to handle_close_request()
      │
      ├─ no prompt needed ─────────────┐
      │                                │
      └─ unsaved changes → ask ─┬─ Save & Exit → QgsProject.write()
                               ├─ Force Exit ────┐
                               └─ Cancel → return, don't exit
                                                 │
                                                 ▼
                         spawn_tree_kill(pid): launch a detached PowerShell
                         (CREATE_NO_WINDOW; after a 2 s delay runs taskkill /F /T)
                                                 │
                                                 ▼
                                   os._exit(0): the main process dies instantly
```

Key points:

1. **Cleanup by an external process**: `taskkill` runs from another process after a delay, so even if the QGIS main process is already deadlocked or unresponsive, the cleanup still completes.
2. **`os._exit(0)` skips teardown**: no `atexit` handlers, no `QSettings` flush, no plugin `unload()` — exactly the places where the hang usually lives.
3. **The 2-second delay** leaves a window for the main process to exit on its own; if it is already gone, `taskkill` simply fails silently on the vanished PID.

## Risks and limitations

Read this section before using the plugin.

- **It can lose data**: a force exit kills the entire process tree, so unsaved edits and any processing-algorithm output that hasn't been written out yet are gone. The default configuration asks whenever the project is dirty — keep “prompt to save” on.
- **It kills the whole tree**: `/T` also terminates every child process QGIS started. Long-running jobs launched from inside QGIS (Processing's `python.exe`, external scripts, render workers…) die with it.
- **The root cause is untouched**: whatever made QGIS hang on exit (network data-source timeouts, a blocking plugin `unload()`, `QSettings` sync locks…) is still there. If you want a graceful exit, track down the specific plugin or data source.
- **Not every exit path is covered**: only the main window's close event is intercepted. Windows shutdown/logoff, Task Manager's “End task”, or launching `qgis --noplugins` never pass through this plugin.
- **Windows only**.

## Repository layout

```text
qgis-close-guard/
├── qgis_close_guard/          # the plugin itself; this folder is the install unit
│   ├── __init__.py            # classFactory entry point
│   ├── close_guard.py         # all logic: event interception, dialogs, external cleanup, menu & settings
│   └── metadata.txt           # QGIS plugin metadata (name, version, minimum QGIS version)
├── .gitignore
├── LICENSE
├── README.md                  # 中文说明
└── README_EN.md               # this file
```

## Development & debugging

- After editing, use **Plugins → Plugin Reloader** (or disable/enable the plugin in the plugin manager) to reload without restarting QGIS.
- To temporarily disable the plugin without uninstalling, uncheck “Close Guard” in the plugin manager.
- While debugging, test the exit path on a project **without unsaved changes** first, then move on to “Save & Exit”.

## FAQ

**Q: clicking close still freezes QGIS, why?**
First make sure the plugin is enabled (ticked in the plugin manager) and that the menu **Plugins → Close Guard** exists. Multiple copies of the plugin under the same name can cause an old version to load.

**Q: can it exit silently, without any dialog?**
Yes: **Plugins → Close Guard → Settings…**, choose “Don't ask, just kill all processes”. Be aware that unsaved changes will no longer be flagged.

**Q: why does it need an external process at all?**
The deadlock usually lives in the main thread's shutdown sequence, and at that point the main thread can no longer run *any* cleanup code of its own. Only a detached, independent process can be relied on.

**Q: could it corrupt my project file?**
`Save & Exit` only calls QGIS's own `QgsProject.write()`; the plugin never rewrites project contents by hand. A failed write triggers a confirmation instead of silently discarding anything.

## License

[MIT](LICENSE). Use, modify and redistribute freely; keep the copyright notice.

## Disclaimer

This plugin achieves a fast exit by forcibly terminating the process — it is a last-resort tool. Back up important projects before use, and make sure the exit mode you choose matches your data-safety requirements. The author accepts no liability for data loss caused by a forced exit.

---

*Author: Juines*

> AI生成
