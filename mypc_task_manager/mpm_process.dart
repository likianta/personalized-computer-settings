import 'dart:async';
import 'dart:convert';
import 'dart:ffi';
import 'dart:io';

import 'package:ffi/ffi.dart';
import 'package:flutter/foundation.dart';

import 'mpm_config.dart';
import 'mpm_paths.dart';

/// An error whose message is meant to be shown to the user as-is.
class MpmError implements Exception {
  MpmError(this.message);

  final String message;

  @override
  String toString() => message;
}

class ProcInfo {
  ProcInfo({required this.alive, required this.createdAt});

  final bool alive;

  /// Win32 process creation time (FILETIME, 100ns since 1601).
  ///
  /// Stored next to the pid so that a recycled pid is not mistaken for one of
  /// our still-running processes (the old Python version could kill an
  /// unrelated process after a restart).
  final int? createdAt;
}

/// Minimal Win32 process probing (no polling `tasklist` process per tick).
class WinProcess {
  static final DynamicLibrary _k32 = DynamicLibrary.open('kernel32.dll');

  static final int Function(int, int, int) _openProcess = _k32
      .lookupFunction<
        IntPtr Function(Uint32, Int32, Uint32),
        int Function(int, int, int)
      >('OpenProcess');
  static final int Function(int) _closeHandle = _k32
      .lookupFunction<Int32 Function(IntPtr), int Function(int)>('CloseHandle');
  static final int Function(int, Pointer<Uint32>) _getExitCodeProcess = _k32
      .lookupFunction<
        Int32 Function(IntPtr, Pointer<Uint32>),
        int Function(int, Pointer<Uint32>)
      >('GetExitCodeProcess');
  static final int Function(
    int,
    Pointer<Uint64>,
    Pointer<Uint64>,
    Pointer<Uint64>,
    Pointer<Uint64>,
  )
  _getProcessTimes = _k32
      .lookupFunction<
        Int32 Function(
          IntPtr,
          Pointer<Uint64>,
          Pointer<Uint64>,
          Pointer<Uint64>,
          Pointer<Uint64>,
        ),
        int Function(
          int,
          Pointer<Uint64>,
          Pointer<Uint64>,
          Pointer<Uint64>,
          Pointer<Uint64>,
        )
      >('GetProcessTimes');

  static const int _processQueryLimitedInformation = 0x1000;
  static const int _stillActive = 259;

  static ProcInfo? query(int pid) {
    if (pid <= 0) return null;
    final handle = _openProcess(_processQueryLimitedInformation, 0, pid);
    if (handle == 0) return null;
    final code = calloc<Uint32>();
    final created = calloc<Uint64>();
    final exited = calloc<Uint64>();
    final kernel = calloc<Uint64>();
    final user = calloc<Uint64>();
    try {
      if (_getExitCodeProcess(handle, code) == 0) return null;
      int? createdAt;
      if (_getProcessTimes(handle, created, exited, kernel, user) != 0) {
        createdAt = created.value;
      }
      return ProcInfo(alive: code.value == _stillActive, createdAt: createdAt);
    } finally {
      _closeHandle(handle);
      calloc.free(code);
      calloc.free(created);
      calloc.free(exited);
      calloc.free(kernel);
      calloc.free(user);
    }
  }

  /// `true` when [pid] is still the very process we spawned from [createdAt].
  static bool isAlive(int pid, int? createdAt) {
    final info = query(pid);
    if (info == null || !info.alive) return false;
    if (createdAt != null &&
        info.createdAt != null &&
        info.createdAt != createdAt) {
      return false; // pid was recycled by an unrelated process
    }
    return true;
  }

  /// Kills the whole process tree, like the old `psutil` recursive kill.
  static Future<void> killTree(int pid) async {
    if (pid <= 0) return;
    try {
      await Process.run('taskkill', ['/PID', '$pid', '/T', '/F']);
    } catch (_) {
      // nothing to kill
    }
  }
}

/// The Windows Job Object that owns every `cmd.exe` we spawn.
///
/// The job is created with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, which means
/// the kernel terminates every process inside it as soon as the last handle to
/// the job is closed - and that happens automatically when this app process
/// goes away, no matter how: window closed, normal exit, or force killed
/// (`taskkill /F`, Task Manager, a killed `flutter run`, a crashed debugger).
///
/// Children inherit the job, so the grandchildren behind `cmd.exe`
/// (`node` / `python` / `dufs` / `bore`) are covered too, and killing `cmd.exe`
/// alone can never leave one of them behind.
class WinJob {
  static final DynamicLibrary _k32 = DynamicLibrary.open('kernel32.dll');

  static final int Function(int, int, int) _openProcess = _k32
      .lookupFunction<
        IntPtr Function(Uint32, Int32, Uint32),
        int Function(int, int, int)
      >('OpenProcess');
  static final int Function(int) _closeHandle = _k32
      .lookupFunction<Int32 Function(IntPtr), int Function(int)>('CloseHandle');
  static final int Function(int, Pointer<Utf16>) _createJobObject = _k32
      .lookupFunction<
        IntPtr Function(IntPtr, Pointer<Utf16>),
        int Function(int, Pointer<Utf16>)
      >('CreateJobObjectW');
  static final int Function(int, int, int, int) _setInformationJobObject = _k32
      .lookupFunction<
        Int32 Function(IntPtr, Int32, IntPtr, Uint32),
        int Function(int, int, int, int)
      >('SetInformationJobObject');
  static final int Function(int, int) _assignProcessToJobObject = _k32
      .lookupFunction<
        Int32 Function(IntPtr, IntPtr),
        int Function(int, int)
      >('AssignProcessToJobObject');

  static const int _jobObjectExtendedLimitInformation = 9;
  static const int _limitKillOnJobClose = 0x2000;
  static const int _processTerminate = 0x0001;
  static const int _processSetQuota = 0x0100;

  /// `sizeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION)` on x64.
  static const int _extendedLimitSize = 144;

  /// `offsetof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION, BasicLimitInformation
  /// .LimitFlags)` on x64.
  static const int _limitFlagsOffset = 16;

  int? _handle;

  /// `true` while the job exists; when job creation failed we fall back to
  /// plain `taskkill` and lose the force-kill protection.
  bool get active => handle != 0;

  int get handle => _handle ??= _create();

  int _create() {
    final job = _createJobObject(0, nullptr);
    if (job == 0) return 0;
    final info = calloc<Uint8>(_extendedLimitSize);
    try {
      (info + _limitFlagsOffset).cast<Uint32>().value = _limitKillOnJobClose;
      final ok = _setInformationJobObject(
        job,
        _jobObjectExtendedLimitInformation,
        info.address,
        _extendedLimitSize,
      );
      if (ok == 0) {
        _closeHandle(job);
        return 0;
      }
    } finally {
      calloc.free(info);
    }
    return job;
  }

  /// Puts the freshly started [pid] (the `cmd.exe`) into the job, so that it
  /// and everything it starts dies together with this app.
  bool assign(int pid) {
    final job = handle;
    if (job == 0) return false;
    final process = _openProcess(_processSetQuota | _processTerminate, 0, pid);
    if (process == 0) return false;
    try {
      return _assignProcessToJobObject(job, process) != 0;
    } finally {
      _closeHandle(process);
    }
  }
}

class ProcHandle {
  ProcHandle({required this.pid, required this.cmd, this.createdAt});

  final int pid;
  final String cmd;
  final int? createdAt;

  Map<String, dynamic> toJson() => {
    'pid': pid,
    'createdAt': createdAt,
    'cmd': cmd,
  };
}

class CardRun {
  CardRun({required this.name, required this.startedAt, required this.procs});

  final String name;
  final DateTime startedAt;
  final List<ProcHandle> procs;

  Duration get uptime => DateTime.now().difference(startedAt);

  String get pidText => procs.map((e) => e.pid).join(', ');
}

/// Starts / stops the card commands and keeps the running set on disk.
///
/// Lifetime design:
/// * every spawned `cmd.exe` is put into a [WinJob] with
///   `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, so closing the window, quitting
///   normally or force killing the app all terminate the commands (and their
///   children) - nothing is left running behind a dead app;
/// * `state.json` is only a snapshot of the *current* run, for debugging; it is
///   never read back, so a previous run can never be re-attached as "Running"
///   (the old code did that and adopted processes whose parent was long gone);
/// * the 2s poll only drops cards whose process already exited, so the UI stops
///   showing a dead card.
class ProcessController extends ChangeNotifier {
  ProcessController({required this.paths, required this.settings});

  final AppPaths paths;
  final AppSettings settings;

  final Map<String, CardRun> _runs = {};
  final Map<String, String> _errors = {};
  final WinJob _job = WinJob();

  Timer? _poll;
  RandomAccessFile? _log;
  String? _lastError;
  bool _saving = false;
  bool _dirty = false;
  String? _cachedIp;

  Map<String, CardRun> get runs => Map.unmodifiable(_runs);
  String? get lastError => _lastError;

  CardRun? runFor(String name) => _runs[name];
  String? errorFor(String name) => _errors[name];

  /// Names of running cards that no longer exist in `config.yaml`.
  Set<String> orphans(Iterable<String> knownNames) =>
      _runs.keys.where((e) => !knownNames.contains(e)).toSet();

  Future<void> init() async {
    await _openLog();
    if (!_job.active) {
      _lastError =
          'Could not create the Windows job object; the started commands may '
          'survive if this app is force killed.';
    }
    _runs.clear(); // never adopt what a previous run left in state.json
    await _save();
    _poll = Timer.periodic(const Duration(seconds: 2), (_) => _checkAlive());
  }

  @override
  void dispose() {
    _poll?.cancel();
    _log?.close();
    super.dispose();
  }

  // ---------------------------------------------------------------- lifecycle

  Future<void> start(TaskItem item) async {
    if (_runs.containsKey(item.name)) return;
    _errors.remove(item.name);

    final started = <ProcHandle>[];
    try {
      final args = item.argValues;
      final cwd = item.cwd == null ? null : (await expand(item.cwd!, args)).trim();
      for (final raw in item.cmds) {
        final cmd = (await expand(raw, args)).trim();
        if (cmd.isEmpty) continue;
        final process = await _spawn(
          item.name,
          cmd,
          cwd?.isEmpty == true ? null : cwd,
        );
        final info = WinProcess.query(process.pid);
        started.add(
          ProcHandle(pid: process.pid, cmd: cmd, createdAt: info?.createdAt),
        );
      }
      if (started.isEmpty) {
        throw MpmError('This card has no runnable command.');
      }
    } catch (e) {
      // Roll back the commands that did start, otherwise a half-started card
      // would leak processes with no way to stop them from the UI.
      for (final proc in started) {
        await WinProcess.killTree(proc.pid);
      }
      _errors[item.name] = _friendly(e);
      notifyListeners();
      return;
    }

    _runs[item.name] = CardRun(
      name: item.name,
      startedAt: DateTime.now(),
      procs: started,
    );
    _writeLog(
      item.name,
      '--- started (${started.map((e) => e.pid).join(', ')}) ---',
    );
    await _save();
    notifyListeners();
  }

  Future<void> stop(String name) async {
    final run = _runs.remove(name);
    _errors.remove(name);
    if (run != null) {
      for (final proc in run.procs) {
        await WinProcess.killTree(proc.pid);
      }
      _writeLog(name, '--- stopped ---');
    }
    await _save();
    notifyListeners();
  }

  Future<void> rename(String from, String to) async {
    final run = _runs.remove(from);
    if (run == null) return;
    _runs[to] = CardRun(name: to, startedAt: run.startedAt, procs: run.procs);
    final error = _errors.remove(from);
    if (error != null) _errors[to] = error;
    await _save();
    notifyListeners();
  }

  // ------------------------------------------------------------------- expand

  /// Expands `$args` and the legacy `<tag>` placeholders used by config.yaml.
  ///
  /// `$name` is only replaced when `name` is declared in the card's `args`, so
  /// a stray `$` inside a command stays untouched instead of blowing up. The
  /// `$args` pass runs first, which lets an argument value use `<tags>` itself
  /// (e.g. `dir: <likianta>/temp/2026-12`).
  Future<String> expand(String expr, Map<String, String> args) async {
    final withArgs = expr.replaceAllMapped(
      RegExp(r'\$(\w+)'),
      (match) => args[match.group(1)!] ?? match.group(0)!,
    );
    final re = RegExp(r'<(\w+)>');
    final out = StringBuffer();
    var last = 0;
    for (final match in re.allMatches(withArgs)) {
      out.write(withArgs.substring(last, match.start));
      out.write(await _tagValue(match.group(1)!));
      last = match.end;
    }
    out.write(withArgs.substring(last));
    return out.toString();
  }

  Future<String> _tagValue(String tag) async {
    switch (tag) {
      case 'bore':
        final secret = settings.boreSecret.trim();
        if (secret.isEmpty) {
          throw MpmError(
            'No bore secret configured: fill it in Settings (top right) or set '
            'the BORE_SECRET environment variable.',
          );
        }
        return 'bore local -s $secret -t ${settings.boreIp}';
      case 'ip':
        return _wifiIp();
      case 'likianta':
        return 'C:/Likianta';
      case 'por':
        return 'poetry run';
      case 'pox':
        return 'poetry run python';
      case 'py':
      case 'python':
        return 'python';
      case 'strun':
        return 'uv run --no-sync --frozen streamlit run '
            '--browser.gatherUsageStats false --runner.magicEnabled false '
            '--server.headless true --server.port';
      case 'strun_old':
        return 'poetry run -- streamlit run '
            '--browser.gatherUsageStats false --runner.magicEnabled false '
            '--server.headless true --server.port';
    }
    throw MpmError(
      'Unknown placeholder <$tag> (supported: <bore> <ip> <likianta> <por> '
      '<pox> <py> <python> <strun> <strun_old>).',
    );
  }

  Future<String> _wifiIp() async {
    if (_cachedIp != null) return _cachedIp!;
    final result = await Process.run('ipconfig', [], runInShell: true);
    final output = '${result.stdout}';
    final anchor = output.indexOf('Wireless LAN adapter Wi-Fi');
    final scope = anchor >= 0 ? output.substring(anchor) : output;
    final match = RegExp(r'IPv4[^:]*:\s*([0-9.]+)').firstMatch(scope);
    if (match == null) {
      throw MpmError('Could not read the local IP address from ipconfig.');
    }
    return _cachedIp = match.group(1)!;
  }

  // ---------------------------------------------------------------- internals

  Future<Process> _spawn(String card, String cmd, String? cwd) async {
    final env = Map<String, String>.from(Platform.environment);
    env.remove('VIRTUAL_ENV'); // same as the old app
    _writeLog(card, '\$ $cmd${cwd == null ? '' : '   (cwd: $cwd)'}');
    final process = await Process.start(
      'cmd.exe',
      ['/c', cmd],
      workingDirectory: cwd,
      environment: env,
      runInShell: false,
    );
    if (!_job.assign(process.pid)) {
      _writeLog(
        card,
        '[warn] pid ${process.pid} could not be put into the job object, it '
        'may outlive a force killed app',
      );
    }
    process.stdout
        .transform(utf8.decoder)
        .transform(const LineSplitter())
        .listen((line) => _writeLog(card, line));
    process.stderr
        .transform(utf8.decoder)
        .transform(const LineSplitter())
        .listen((line) => _writeLog(card, '[err] $line'));
    unawaited(
      process.exitCode.then((code) {
        _writeLog(card, '--- exit code $code ---');
        _checkAlive();
      }),
    );
    return process;
  }

  void _checkAlive() {
    var changed = false;
    for (final entry in _runs.entries.toList()) {
      final alive = entry.value.procs
          .where((e) => WinProcess.isAlive(e.pid, e.createdAt))
          .toList();
      if (alive.length == entry.value.procs.length) continue;
      changed = true;
      if (alive.isEmpty) {
        _runs.remove(entry.key);
      } else {
        entry.value.procs
          ..clear()
          ..addAll(alive);
      }
    }
    if (!changed) return;
    notifyListeners();
    unawaited(_save());
  }

  /// Snapshot of the current run, for debugging only - never read back.
  Future<void> _save() async {
    if (_saving) {
      _dirty = true;
      return;
    }
    _saving = true;
    try {
      do {
        _dirty = false;
        final data = {
          'version': 3,
          'savedAt': DateTime.now().toIso8601String(),
          'cards': {
            for (final entry in _runs.entries)
              entry.key: {
                'startedAt': entry.value.startedAt.toIso8601String(),
                'procs': [for (final proc in entry.value.procs) proc.toJson()],
              },
          },
        };
        final tmp = File('${paths.statePath}.tmp');
        await tmp.writeAsString(
          const JsonEncoder.withIndent('  ').convert(data),
          flush: true,
        );
        if (await paths.stateFile.exists()) await paths.stateFile.delete();
        await tmp.rename(paths.statePath);
      } while (_dirty);
    } catch (e) {
      _lastError = 'Failed to write state.json: $e';
      notifyListeners();
    } finally {
      _saving = false;
    }
  }

  Future<void> _openLog() async {
    try {
      _log = await File(paths.logPath).open(mode: FileMode.write);
    } catch (_) {
      _log = null; // logs are best effort only
    }
  }

  void _writeLog(String card, String line) {
    try {
      _log?.writeStringSync(
        '${DateTime.now().toIso8601String().substring(11, 19)} [$card] $line\n',
      );
    } catch (_) {
      // ignore
    }
  }

  static String _friendly(Object error) {
    if (error is MpmError) return error.message;
    if (error is ProcessException) {
      return 'Failed to start: ${error.message} (${error.executable})';
    }
    return 'Failed to start: $error';
  }
}
