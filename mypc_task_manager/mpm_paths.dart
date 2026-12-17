import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:path/path.dart' as p;

/// Resolves where MPM keeps `config.yaml` and its runtime files.
///
/// Layout: the Flutter scaffolding (`pubspec.yaml`, `windows/`, `build/`) sits
/// in the repository root, while the Dart sources, `config.yaml` and the
/// runtime files live in `mypc_task_manager/`. The app can be started from
/// either place - `flutter run -t mypc_task_manager/main.dart` (cwd = root) or
/// by double clicking `build\windows\x64\runner\Release\mypc_task_manager.exe`
/// - so we walk upwards until the directory holding `config.yaml` is found.
class AppPaths {
  AppPaths(this.home);

  /// Directory holding `config.yaml`, `state.json`, `runtime.log`, ...
  final String home;

  static AppPaths? _instance;

  static AppPaths get instance =>
      _instance ?? (throw StateError('AppPaths.resolve() was not called'));

  static AppPaths resolve() {
    if (_instance != null) return _instance!;
    final starts = <String>{
      Directory.current.path,
      p.dirname(Platform.resolvedExecutable),
    };
    for (final start in starts) {
      var dir = p.normalize(p.absolute(start));
      for (var depth = 0; depth < 9; depth++) {
        final nested = p.join(dir, 'mypc_task_manager');
        if (File(p.join(nested, 'config.yaml')).existsSync()) {
          return _instance = AppPaths(nested);
        }
        if (_looksLikeHome(dir)) return _instance = AppPaths(dir);
        final parent = p.dirname(dir);
        if (parent == dir) break;
        dir = parent;
      }
    }
    return _instance = AppPaths(
      p.join(p.normalize(p.absolute(Directory.current.path)), 'mypc_task_manager'),
    );
  }

  /// Fallback for the flat layout where the sources and `config.yaml` share
  /// one directory (the way the project was laid out before the move).
  static bool _looksLikeHome(String dir) =>
      File(p.join(dir, 'config.yaml')).existsSync() &&
      File(p.join(dir, 'main.dart')).existsSync();

  String get configPath => p.join(home, 'config.yaml');
  String get statePath => p.join(home, 'state.json');
  String get legacyStatePath => p.join(home, '_running_tasks.json');
  String get appSettingsPath => p.join(home, 'app_settings.json');
  String get logPath => p.join(home, 'runtime.log');

  File get configFile => File(configPath);
  File get stateFile => File(statePath);
  File get legacyStateFile => File(legacyStatePath);
  File get appSettingsFile => File(appSettingsPath);
  File get logFile => File(logPath);
}

/// App level preferences (currently the bore relay credentials).
///
/// Persisted to `app_settings.json` next to `config.yaml` so that they survive
/// restarts without touching the card list.
class AppSettings extends ChangeNotifier {
  AppSettings(this.paths);

  final AppPaths paths;

  String boreSecret = '';
  String boreIp = '47.102.108.149';

  /// Where [boreSecret] came from, for display only.
  String secretSource = 'unset';

  Future<void> load() async {
    final envSecret = Platform.environment['BORE_SECRET']?.trim() ?? '';
    if (envSecret.isNotEmpty) {
      boreSecret = envSecret;
      secretSource = 'env:BORE_SECRET';
    }
    final file = paths.appSettingsFile;
    if (await file.exists()) {
      try {
        final decoded = jsonDecode(await file.readAsString());
        if (decoded is Map) {
          final secret = decoded['boreSecret'];
          if (secret is String && secret.trim().isNotEmpty) {
            boreSecret = secret;
            secretSource = 'app_settings.json';
          }
          final ip = decoded['boreIp'];
          if (ip is String && ip.trim().isNotEmpty) boreIp = ip;
        }
      } catch (_) {
        // ignore a broken settings file, defaults are good enough
      }
    }
    notifyListeners();
  }

  Future<void> update({required String secret, required String ip}) async {
    boreSecret = secret.trim();
    boreIp = ip.trim().isEmpty ? '47.102.108.149' : ip.trim();
    secretSource = boreSecret.isEmpty ? 'unset' : 'app_settings.json';
    await paths.appSettingsFile.writeAsString(
      const JsonEncoder.withIndent('  ')
          .convert({'boreSecret': boreSecret, 'boreIp': boreIp}),
      flush: true,
    );
    notifyListeners();
  }
}
