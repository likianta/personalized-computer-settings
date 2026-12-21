"""Card process control: cmd.exe spawning, a Windows Job Object, runtime.log.

Port of mpm_process.dart. The lifetime design is the same:

* every spawned `cmd.exe` is put into a job created with
  `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, so closing the window, quitting or
  force killing the app terminates the commands and their children - nothing is
  left running behind a dead app;
* `state.json` is only a snapshot of the *current* run, for debugging; it is
  never read back, so a previous run can never be re-attached as "Running";
* the poll only drops cards whose processes already exited.
"""

from __future__ import annotations

import atexit
import ctypes
import json
import os
import re
import subprocess
import threading
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from mpm_flet_config import ConfigError, TaskItem
from mpm_flet_paths import AppPaths, AppSettings

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class _BasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
        ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _ExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


_kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
_kernel32.CreateJobObjectW.restype = wintypes.HANDLE
_kernel32.SetInformationJobObject.argtypes = (
    wintypes.HANDLE,
    ctypes.c_int,
    wintypes.LPVOID,
    wintypes.DWORD,
)
_kernel32.SetInformationJobObject.restype = wintypes.BOOL
_kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
_kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
_kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
_kernel32.GetExitCodeProcess.restype = wintypes.BOOL
_kernel32.GetProcessTimes.argtypes = (
    wintypes.HANDLE,
    ctypes.POINTER(wintypes.FILETIME),
    ctypes.POINTER(wintypes.FILETIME),
    ctypes.POINTER(wintypes.FILETIME),
    ctypes.POINTER(wintypes.FILETIME),
)
_kernel32.GetProcessTimes.restype = wintypes.BOOL

_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259


class WinJob:
    """The job object that owns every `cmd.exe` this app spawns.

    With `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` the kernel terminates every
    process inside the job as soon as the last handle to it is closed - which
    happens when this process goes away, no matter how: window closed, normal
    exit, or force killed. Children inherit the job, so the grandchildren behind
    `cmd.exe` (`node` / `python` / `dufs` / `bore`) are covered too.
    """

    def __init__(self) -> None:
        self._handle: int | None = None

    @property
    def handle(self) -> int:
        if self._handle is None:
            self._handle = self._create()
        return self._handle

    @property
    def active(self) -> bool:
        return self.handle != 0

    def _create(self) -> int:
        job = _kernel32.CreateJobObjectW(None, None)
        if not job:
            return 0
        info = _ExtendedLimitInformation()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = _kernel32.SetInformationJobObject(
            job,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            _kernel32.CloseHandle(job)
            return 0
        return job

    def assign(self, pid: int) -> bool:
        """Puts a freshly started `cmd.exe` into the job."""
        job = self.handle
        if not job:
            return False
        process = _kernel32.OpenProcess(
            _PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid
        )
        if not process:
            return False
        try:
            return bool(_kernel32.AssignProcessToJobObject(job, process))
        finally:
            _kernel32.CloseHandle(process)

    def close(self) -> None:
        if self._handle:
            _kernel32.CloseHandle(self._handle)
            self._handle = 0


@dataclass
class ProcInfo:
    alive: bool
    created_at: int | None


class WinProcess:
    """Minimal Win32 process probing (no polling `tasklist` per tick)."""

    @staticmethod
    def query(pid: int) -> ProcInfo | None:
        if pid <= 0:
            return None
        handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            code = wintypes.DWORD()
            if not _kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return None
            created_at = None
            created = wintypes.FILETIME()
            exited = wintypes.FILETIME()
            kernel = wintypes.FILETIME()
            user = wintypes.FILETIME()
            if _kernel32.GetProcessTimes(
                handle,
                ctypes.byref(created),
                ctypes.byref(exited),
                ctypes.byref(kernel),
                ctypes.byref(user),
            ):
                created_at = (created.dwHighDateTime << 32) | created.dwLowDateTime
            return ProcInfo(alive=code.value == _STILL_ACTIVE, created_at=created_at)
        finally:
            _kernel32.CloseHandle(handle)

    @staticmethod
    def is_alive(pid: int, created_at: int | None) -> bool:
        """`True` when [pid] is still the very process we spawned.

        The creation time guards against a recycled pid being mistaken for one
        of our still-running processes.
        """
        info = WinProcess.query(pid)
        if info is None or not info.alive:
            return False
        if created_at is not None and info.created_at is not None:
            return info.created_at == created_at
        return True

    @staticmethod
    def kill_tree(pid: int) -> None:
        if pid <= 0:
            return
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                check=False,
            )
        except OSError:
            pass


@dataclass
class ProcHandle:
    pid: int
    cmd: str
    created_at: int | None = None

    def to_json(self) -> dict[str, Any]:
        return {"pid": self.pid, "createdAt": self.created_at, "cmd": self.cmd}


@dataclass
class CardRun:
    name: str
    started_at: datetime
    procs: list[ProcHandle] = field(default_factory=list)

    @property
    def uptime(self) -> float:
        return (datetime.now() - self.started_at).total_seconds()

    @property
    def pid_text(self) -> str:
        return ", ".join(str(proc.pid) for proc in self.procs)


class ProcessController:
    """Starts / stops the card commands and keeps the running set on disk."""

    def __init__(self, paths: AppPaths, settings: AppSettings) -> None:
        self.paths = paths
        self.settings = settings
        self.last_error: str | None = None
        self._runs: dict[str, CardRun] = {}
        self._errors: dict[str, str] = {}
        self._lock = threading.RLock()
        self._job = WinJob()
        self._log = None
        self._cached_ip: str | None = None

    # ------------------------------------------------------------- lifecycle

    def init(self) -> None:
        self.paths.ensure_data_dir()
        try:
            self._log = open(self.paths.log_path, "w", encoding="utf-8")
        except OSError:
            self._log = None  # logs are best effort only
        if not self._job.active:
            self.last_error = (
                "Could not create the Windows job object; the started commands "
                "may survive if this app is force killed."
            )
        # Never adopt what a previous run left in state.json.
        self._runs.clear()
        self._save_state()
        atexit.register(self._job.close)

    @property
    def runs(self) -> dict[str, CardRun]:
        return dict(self._runs)

    def run_for(self, name: str) -> CardRun | None:
        return self._runs.get(name)

    def error_for(self, name: str) -> str | None:
        return self._errors.get(name)

    def orphans(self, known_names: set[str]) -> list[str]:
        return [name for name in self._runs if name not in known_names]

    def start(self, item: TaskItem) -> None:
        if item.name in self._runs:
            return
        self._errors.pop(item.name, None)

        started: list[ProcHandle] = []
        try:
            args = item.arg_values
            cwd = self.expand(item.cwd, args).strip() if item.cwd else None
            for raw in item.cmds:
                cmd = self.expand(raw, args).strip()
                if not cmd:
                    continue
                process = self._spawn(item.name, cmd, cwd or None)
                info = WinProcess.query(process.pid)
                started.append(
                    ProcHandle(
                        pid=process.pid,
                        cmd=cmd,
                        created_at=None if info is None else info.created_at,
                    )
                )
            if not started:
                raise ConfigError("This card has no runnable command.")
        except Exception as exc:
            # Roll back the commands that did start, otherwise a half-started
            # card would leak processes with no way to stop them from the UI.
            for proc in started:
                WinProcess.kill_tree(proc.pid)
            self._errors[item.name] = _friendly(exc)
            return

        with self._lock:
            self._runs[item.name] = CardRun(
                name=item.name,
                started_at=datetime.now(),
                procs=started,
            )
        self._write_log(item.name, f"--- started ({', '.join(str(p.pid) for p in started)}) ---")
        self._save_state()

    def stop(self, name: str) -> None:
        with self._lock:
            run = self._runs.pop(name, None)
        self._errors.pop(name, None)
        if run is not None:
            self._write_log(name, "--- stopped ---")
            # taskkill takes ~1-2s on Windows; keep it off the UI event loop so
            # the card flips to "stopped" immediately.
            threading.Thread(
                target=self._kill_run, args=(run,), daemon=True
            ).start()
        self._save_state()

    @staticmethod
    def _kill_run(run: CardRun) -> None:
        for proc in run.procs:
            WinProcess.kill_tree(proc.pid)

    def rename(self, old: str, new: str) -> None:
        with self._lock:
            run = self._runs.pop(old, None)
            if run is None:
                return
            self._runs[new] = CardRun(
                name=new, started_at=run.started_at, procs=run.procs
            )
        error = self._errors.pop(old, None)
        if error is not None:
            self._errors[new] = error
        self._save_state()

    def poll(self) -> bool:
        """Drops cards whose processes exited; returns `True` when state moved."""
        changed = False
        with self._lock:
            for name, run in list(self._runs.items()):
                alive = [
                    proc
                    for proc in run.procs
                    if WinProcess.is_alive(proc.pid, proc.created_at)
                ]
                if len(alive) == len(run.procs):
                    continue
                changed = True
                if not alive:
                    self._runs.pop(name, None)
                else:
                    run.procs = alive
        if changed:
            self._save_state()
        return changed

    # ---------------------------------------------------------------- expand

    def expand(self, expr: str, args: dict[str, str]) -> str:
        """Expands `$name` arguments and implicit variables.

        Explicit card `args` win over implicit variables, which are either
        built into MPM (e.g. `$python`, `$bore`, `$likianta`) or read from
        `os.environ`. An explicit value may reference implicit variables
        itself. An unknown `$name` is left untouched, so a stray `$` inside
        a command stays literal.
        """
        return self._expand(expr, args, frozenset())

    def _expand(
        self, expr: str, args: dict[str, str], seen: frozenset[str]
    ) -> str:
        def replace(match: "re.Match[str]") -> str:
            name = match.group(1)
            if name in args:
                if name in seen:
                    return match.group(0)
                return self._expand(str(args[name]), args, seen | {name})
            value = self._implicit_value(name)
            return match.group(0) if value is None else value

        return re.sub(r"\$(\w+)", replace, expr)

    def _implicit_value(self, name: str) -> str | None:
        if name == "bore":
            secret = self.settings.bore_secret.strip()
            if not secret:
                raise ConfigError(
                    "No bore secret configured: fill it in Settings (top right) "
                    "or set the BORE_SECRET environment variable."
                )
            return f"bore local -s {secret} -t {self.settings.bore_ip}"
        if name == "ip":
            return self._wifi_ip()
        if name == "likianta":
            return "C:/Likianta"
        if name == "por":
            return "poetry run"
        if name == "pox":
            return "poetry run python"
        if name in ("py", "python"):
            return "python"
        if name == "strun":
            return (
                "uv run --no-sync --frozen streamlit run "
                "--browser.gatherUsageStats false --runner.magicEnabled false "
                "--server.headless true --server.port"
            )
        if name == "strun_old":
            return (
                "poetry run -- streamlit run "
                "--browser.gatherUsageStats false --runner.magicEnabled false "
                "--server.headless true --server.port"
            )
        if name in os.environ:
            return os.environ[name]
        upper = name.upper()
        if upper in os.environ:
            return os.environ[upper]
        return None

    def _wifi_ip(self) -> str:
        if self._cached_ip:
            return self._cached_ip
        result = subprocess.run(["ipconfig"], capture_output=True, check=False)
        output = _decode(result.stdout or b"")
        anchor = output.find("Wireless LAN adapter Wi-Fi")
        scope = output[anchor:] if anchor >= 0 else output
        for line in scope.splitlines():
            if "IPv4" in line and ":" in line:
                candidate = line.split(":", 1)[1].strip()
                if candidate:
                    self._cached_ip = candidate
                    return candidate
        raise ConfigError("Could not read the local IP address from ipconfig.")

    # ------------------------------------------------------------- internals

    def _spawn(self, card: str, cmd: str, cwd: str | None) -> subprocess.Popen:
        env = dict(os.environ)
        env.pop("VIRTUAL_ENV", None)  # same as the old app
        suffix = "" if cwd is None else f"   (cwd: {cwd})"
        self._write_log(card, f"$ {cmd}{suffix}")
        process = subprocess.Popen(
            ["cmd.exe", "/c", cmd],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if not self._job.assign(process.pid):
            self._write_log(
                card,
                f"[warn] pid {process.pid} could not be put into the job object, "
                "it may outlive a force killed app",
            )
        threading.Thread(
            target=self._pump, args=(card, process), daemon=True
        ).start()
        return process

    def _pump(self, card: str, process: subprocess.Popen) -> None:
        def read(stream, prefix: str) -> None:
            if stream is None:
                return
            for line in stream:
                self._write_log(card, prefix + _decode(line).rstrip("\r\n"))

        readers = [
            threading.Thread(target=read, args=(process.stdout, ""), daemon=True),
            threading.Thread(target=read, args=(process.stderr, "[err] "), daemon=True),
        ]
        for thread in readers:
            thread.start()
        code = process.wait()
        for thread in readers:
            thread.join()
        self._write_log(card, f"--- exit code {code} ---")

    def _save_state(self) -> None:
        """Snapshot of the current run, for debugging only - never read back."""
        with self._lock:
            data = {
                "version": 3,
                "savedAt": datetime.now().isoformat(),
                "cards": {
                    name: {
                        "startedAt": run.started_at.isoformat(),
                        "procs": [proc.to_json() for proc in run.procs],
                    }
                    for name, run in self._runs.items()
                },
            }
        try:
            tmp = self.paths.state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.replace(tmp, self.paths.state_path)
        except OSError as exc:
            self.last_error = f"Failed to write state.json: {exc}"

    def _write_log(self, card: str, line: str) -> None:
        if self._log is None:
            return
        stamp = datetime.now().strftime("%H:%M:%S")
        try:
            with self._lock:
                self._log.write(f"{stamp} [{card}] {line}\n")
                self._log.flush()
        except (OSError, ValueError):
            pass


def _friendly(error: Exception) -> str:
    if isinstance(error, ConfigError):
        return str(error)
    if isinstance(error, OSError) and error.strerror:
        return f"Failed to start: {error.strerror}"
    return f"Failed to start: {error}"


def _decode(raw: bytes) -> str:
    """Console tools mix UTF-8 and the legacy code page; keep both readable."""
    for encoding in ("utf-8", "gbk"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")
