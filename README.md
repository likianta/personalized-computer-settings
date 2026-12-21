# MyPC Task Manager

A card grid that starts and stops daily local services (streamlit apps, `bore`
tunnels, `dufs` shares, …). Every card runs one or more shell commands through
`cmd.exe /c`, with `$args` and implicit `$variables` expanded right before the
command starts.

The app is implemented with
[marioflet](https://github.com/likianta/marioflet) (`import marioflet as mf`):
shadcn controls (`mf.Button`, `mf.Input`, `mf.Dialog`, `mf.Sheet`, …), the
`mf.ShadcnTheme` wrapper (Forui `fcbbbd` tokens: Mist + Blue, shared radius 14)
and marioflet design tokens (`mf.RADIUS`, `mf.SPACE_*`, `mf.FONT_SIZE_*`,
`mf.LIGHT_COLORS`). Fonts are set once with
`mf.set_fonts(ui='HarmonyOS Sans SC Medium', mono='Paper Mono Medium', ...)`.

## Layout

```
personalized-computer-settings/
├─ data/                              <- runtime data (gitignored)
│  ├─ mypc_task_settings.json         <- the card list
│  ├─ runtime.log                     <- command output, truncated on every start
│  └─ state.json                      <- snapshot of running cards (debug only)
├─ mypc_task_manager/
│  ├─ main.py                         <- entry (window setup + mf.run)
│  ├─ app.py                          <- card grid UI and actions
│  ├─ config.py                       <- JSON card store
│  ├─ dialogs.py                      <- card settings sheet / app settings dialog
│  ├─ paths.py                        <- paths and app settings
│  ├─ process.py                      <- process/job control and variable expansion
│  └─ app_settings.json               <- bore secret / relay host (gitignored)
├─ launch_mpm.py                      <- launches the release client
└─ pyproject.toml                     <- Python dependencies (marioflet, watchdog, …)
```

## Requirements

- Windows (the app shells out to `cmd.exe` and uses Win32 job objects to kill
  the process tree).
- [uv](https://docs.astral.sh/uv/) for the Python side: `uv sync` in this
  directory installs the app's dependencies (Python >= 3.14).
- A prebuilt marioflet client from the marioflet checkout:
  `C:\Likianta\workspace\dev.master.likianta\marioflet`
  (debug client for development, release client for `launch_mpm.py` / desktop).
- `$bore` needs a bore secret: set `BORE_SECRET` in the environment, or fill it
  in the Settings dialog, which stores it in `mypc_task_manager/app_settings.json`.

## Running

Desktop / release:

```powershell
uv run python launch_mpm.py
```

Development with the marioflet debug client:

```powershell
cd C:\Likianta\workspace\dev.master.likianta\personalized-computer-settings
uv run python -m marioflet dev -p 8551 --ignore-dirs ..\data `
  -b C:\Likianta\workspace\dev.master.likianta\marioflet\bin\current `
  mypc_task_manager/main.py
```

- `--ignore-dirs ..\data` keeps the watcher away from `data/` (paths resolve
  against the app directory, i.e. `mypc_task_manager/..\data`).
- `--watch dir` (the default) reloads the Python process when any file of
  `mypc_task_manager/` changes.
- `flet run` creates `mypc_task_manager/.flet/` for per-project development
  state; it is disposable and recreated on the next run.
- Get the marionette VM service URI for agent/browser tooling:

```powershell
uv run python -m marioflet sessions    # list active dev sessions
uv run python -m marioflet connect     # prints the http://127.0.0.1:PORT/TOKEN=/ URI
uv run python -m marioflet reload      # restart the python process
uv run python -m marioflet restart     # restart only the Flutter client
uv run python -m marioflet stop        # stop this dev session
```

When several marioflet apps are running at once, pass
`--session <port|session-id|pid>` (for example `--session 8551`) to any of
`connect`, `reload`, `restart`, `focus`, or `stop`.

## Configuration

- Card list: **`data/mypc_task_settings.json`**. Editing it externally is
  picked up automatically through watchdog and refreshes the grid.
- Card Settings edits `name`, `args`, `cmd` and `cwd`. Argument types come from
  the JSON values: `int` → number field, `bool` → switch, a path-like string
  (starting with `$` or containing `/` / `\`) → path field with a folder picker.
- Explicit arguments are referenced as `$name` in `cmd` and `cwd`.
- Implicit variables are built into MPM or read from `os.environ`:
  `$bore`, `$ip`, `$likianta`, `$por`, `$pox`, `$py`, `$python`, `$strun`,
  `$strun_old`. An explicit card `args` entry with the same name overrides the
  implicit value. Unknown `$name` references are kept literally.
- `runtime.log` / `state.json` live in `data/`; the log is truncated on start.
- Every spawned `cmd.exe` is put into a Windows job object created with
  `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, so killing the app terminates every
  started command and its children.
