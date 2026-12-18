# MyPC Task Manager

A card grid that starts and stops my daily local services (streamlit apps,
`bore` tunnels, `dufs` shares, …). Every card runs one or more shell commands
through `cmd.exe /c`, with `$args` and `<likianta> <ip> <bore> <strun> …`
placeholders expanded right before the command starts.

There are three implementations of the same idea in this repository. The card
list lives in `mypc_task_manager/`, this directory is also the Flutter package
root, so read the entry points carefully.

| Version | Entry | Config | Status |
|---|---|---|---|
| Streamlit | `mypc_task_manager/app.py` | `mypc_task_manager/config.yaml` | legacy |
| Flutter | `mypc_task_manager/main.dart` | `mypc_task_manager/config.yaml` | reference implementation |
| Marioflet / Flet | `mypc_task_manager/mpm_flet.py` | `data/mypc_task_settings.json` | new, evaluated |

```
personalized-computer-settings/     <- Flutter package root (pubspec.yaml)
├─ data/                           <- runtime data of the Flet version (gitignored)
│  ├─ mypc_task_settings.json      <- the Flet card list
│  ├─ runtime.log                  <- command output, truncated on every start
│  └─ state.json                   <- snapshot of the running cards (debug only)
├─ mypc_task_manager/              <- all sources and the shared config
│  ├─ app.py                       <- Streamlit version
│  ├─ main.dart, mpm_*.dart        <- Flutter version
│  ├─ mpm_flet*.py                 <- Flet version
│  ├─ config.yaml                  <- card list of the Streamlit and Flutter versions
│  └─ app_settings.json            <- bore secret / relay host (gitignored)
├─ lib/marioflet -> …/marioflet/src/marioflet   (symlink, dev helper)
├─ pubspec.yaml                    <- Flutter package root
└─ pyproject.toml                  <- Python dependencies (streamlit, marioflet, …)
```

## Requirements

- Windows (all three versions shell out to `cmd.exe`; the Flutter and Flet
  versions also use Win32 APIs to kill the process tree).
- [uv](https://docs.astral.sh/uv/) for the Python side:
  `uv sync` in this directory installs everything `app.py` and `mpm_flet.py`
  need. Note the project requires Python >= 3.14.
- Flutter SDK with the Windows desktop toolchain (Visual Studio C++ workload)
  for the Flutter version, and for building the instrumented Flet debug client
  in the marioflet checkout.
- The Flet version additionally needs a prebuilt marioflet debug client from
  the marioflet checkout: `C:\Likianta\workspace\dev.master.likianta\marioflet`
  (build it once with `uv run python -m marioflet build -o bin`; the binary
  lands in `bin/<version>/marioflet_debug.exe`).
- `<bore>` placeholders need a bore secret: set `BORE_SECRET` in the
  environment, or (Flet only) fill it in the Settings dialog, which stores it
  in `mypc_task_manager/app_settings.json`.

## Streamlit version (legacy)

```powershell
cd C:\Likianta\workspace\dev.master.likianta\personalized-computer-settings
uv run streamlit run mypc_task_manager/app.py
```

- Reads `mypc_task_manager/config.yaml` (resolved relative to `app.py`).
- `main(bore_secret='')` is wrapped in `argsense.cli`, so a positional argument
  overrides the bore secret; `BORE_SECRET` is the simpler way.
- No process-tree cleanup: the commands are plain child processes of the
  streamlit server, so closing the browser tab (or the server) leaves the
  started tasks running. Stop them from the cards, or from Task Manager.
- Known limitation: it is a browser page; there is no desktop window, no job
  object and no "kill everything on close".

## Flutter version (reference)

This directory is the Flutter package root, but the Dart entry point is
`mypc_task_manager/main.dart` instead of `lib/main.dart`, so the target must be
given explicitly:

```powershell
cd C:\Likianta\workspace\dev.master.likianta\personalized-computer-settings
flutter run -d windows -t mypc_task_manager/main.dart
# release build
flutter build windows --release -t mypc_task_manager/main.dart
```

- Reads and writes `mypc_task_manager/config.yaml`. Card Settings edits the
  file in place and keeps the comments (`yaml_edit`); external edits are
  detected while the app is open.
- Every spawned `cmd.exe` is put into a Windows job object created with
  `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, so closing the app kills the whole
  process tree. There is no re-attach after a restart.
- Writes `mypc_task_manager/runtime.log` and `mypc_task_manager/state.json`.
- Known limitations: changing the UI means rebuilding; a running
  `build\windows\x64\runner\Debug\mypc_task_manager.exe` locks the build output
  (`cmake --install` fails with exit code 1 until it is closed).

## Marioflet / Flet version

Everything lives in Python, driven through [marioflet](https://github.com/likianta/marioflet)
so that the window can be operated by an agent (marionette) instead of a mouse.
The UI is written against the `marioflet` component facade (`import marioflet
as mf`): shadcn controls (`mf.Button`, `mf.Input`, `mf.Dialog`, `mf.Sheet`,
…), the `mf.ShadcnTheme` wrapper (Forui `fcbbbd` tokens: Mist + Blue, shared
radius 14) and a few re-exported Flet layout primitives (`mf.Column`,
`mf.Text`, `mf.MonoText`, …), so the Flet modules do not import `flet` or
`flet_shadcn_ui` directly. Sizes, spacing and colors come from `mf` design
tokens (`mf.RADIUS`, `mf.SPACE_*`, `mf.FONT_SIZE_*`, `mf.LIGHT_COLORS`).
Fonts are set once with `mf.set_fonts(ui='HarmonyOS Sans SC Medium',
mono='Paper Mono Medium', ...)` with fallback chains. Following the marioflet
tooltip policy, icon/button tooltips are avoided; controls and their states
convey intent on their own.

```powershell
cd C:\Likianta\workspace\dev.master.likianta\personalized-computer-settings
uv run python -m marioflet dev -p 8551 --ignore-dirs ..\data `
  -b C:\Likianta\workspace\dev.master.likianta\marioflet\bin\current `
  mypc_task_manager/mpm_flet.py
```

- `-b/--client-binary-path` points to the prebuilt marioflet debug binary (the
  exe or the directory containing `marioflet_debug.exe`, e.g. the versioned
  `bin\<version>` folder from the marioflet checkout). `MARIOFLET_DEBUG_BINARY`
  works as an alternative; if omitted, marioflet looks under
  `~/.marioflet\<version>\marioflet_debug.exe`. The binary is built once in the
  marioflet checkout with `uv run python -m marioflet build -o bin`.
- `--ignore-dirs ..\data` keeps the watcher away from `data/` (paths resolve
  against the app directory, i.e. `mypc_task_manager/..\data`).
- `--watch dir` (the default) reloads the Python process when any file of
  `mypc_task_manager/` changes.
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
`connect`, `reload`, `restart`, `focus`, or `stop`. Without a selector,
commands use the only active session, or the one in the current project when
it is unambiguous. Active session state lives under
`~/.marioflet/sessions/<port>.json` (or `$MARIOFLET_STATE_DIR`), not in the
project's `.marioflet/` folder; legacy `.marioflet/session.json` files are no
longer used and may be deleted.

- Card list: **`data/mypc_task_settings.json`**, not `config.yaml`. On the first
  start the JSON is created from `config.yaml` (one-way migration); from then on
  the Flet version only reads and writes the JSON, so later edits to
  `config.yaml` do not show up here. Delete the JSON to migrate again.
- Card Settings edits `name`, `args`, `cmd` and `cwd` and writes only the
  changed lines back. Argument types come from the JSON values: `int` → number
  field, `bool` → switch, a path-like string → path field with a folder picker.
- `runtime.log` / `state.json` live in `data/`; the log is truncated on start.
- The same job object trick is used, so killing the app (even force killing the
  python process) terminates every started command and its children.
- Known limitations:
  - the grid has no fixed row height (`GridView` only knows an aspect ratio), so
    cards are shorter than the Flutter ones on the same window width;
  - a Python reload restarts the process, which kills the running cards;
  - the JSON and `config.yaml` are two separate card lists, kept in sync by hand;
  - based on `flet` >= 1.1.4; a few APIs (`ft.padding`) changed between Flet
    builds, so pin the version when something breaks.

## Shared notes

- `config.yaml` is the only file the Streamlit and Flutter versions use; the
  Flet version only reads it once, to seed `data/mypc_task_settings.json`.
- `$args` are referenced as `$name` in `cmd` and `cwd`; `<likianta>` expands to
  `C:/Likianta`, `<ip>` to the local Wi-Fi IPv4 address, `<strun>` to the
  streamlit command prefix, `<bore>` to `bore local -s <secret> -t <relay>`.
- Logs and runtime state are gitignored (`data/`, `mypc_task_manager/runtime.log`,
  `mypc_task_manager/state.json`, `mypc_task_manager/app_settings.json`).
