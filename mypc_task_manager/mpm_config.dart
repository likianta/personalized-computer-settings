import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:yaml/yaml.dart';
import 'package:yaml_edit/yaml_edit.dart';

import 'mpm_paths.dart';

/// Which editor widget one argument needs.
///
/// Derived from the YAML type of the value in `config.yaml`, so the file stays
/// the single source of truth for the settings form.
enum ArgKind {
  /// Free text, edited in a plain text field.
  text,

  /// Text that looks like a filesystem path, gets a folder picker button.
  path,

  /// Integer (`port: 2163`), edited in a numeric field.
  number,

  /// Boolean (`headless: true`), edited with a switch.
  toggle,
}

/// One entry of a card's `args` map: a named value the card refers to as
/// `$key` inside `cmd` / `cwd`.
///
/// The value keeps its YAML type (int / bool / String) so that writing the card
/// back does not turn `2163` into `"2163"`.
class CardArg {
  const CardArg({required this.key, required this.value});

  final String key;

  /// `int`, `bool` or `String`.
  final Object value;

  ArgKind get kind {
    if (value is bool) return ArgKind.toggle;
    if (value is int) return ArgKind.number;
    final text = '$value';
    if (text.startsWith('<') || text.contains('/') || text.contains(r'\')) {
      return ArgKind.path;
    }
    return ArgKind.text;
  }

  String get text => '$value';
}

/// One card in `config.yaml`.
///
/// Schema:
/// ```yaml
/// - name: File Sync Pro        # card title
///   args:                      # parameters, editable in Card settings,
///     port: 2163               # referenced as $port inside cmd / cwd
///   cmd:                       # string, or a list run in order
///     - <strun> $port src/file_sync_pro/ui_st/app.py
///     - <bore> -p $port $port
///   cwd: <likianta>/workspace/dev.master.likianta/file-sync-pro
/// ```
class TaskItem {
  const TaskItem({
    required this.name,
    required this.cmds,
    this.args = const [],
    this.cwd,
  });

  final String name;
  final List<String> cmds;
  final List<CardArg> args;
  final String? cwd;

  /// Argument values as strings, ready for `$key` expansion.
  Map<String, String> get argValues => {
    for (final arg in args) arg.key: arg.text,
  };

  String get cmdText => cmds.join('\n');
}

List<TaskItem> parseTaskItems(String text) {
  final doc = loadYaml(text);
  if (doc == null) return const [];
  if (doc is! YamlList) {
    throw const FormatException(
      'config.yaml must be a list of cards ("- name: ...").',
    );
  }
  final items = <TaskItem>[];
  for (var i = 0; i < doc.nodes.length; i++) {
    final raw = doc.nodes[i].value;
    if (raw is! Map) {
      throw FormatException('config.yaml entry #${i + 1} is not a map.');
    }
    final name = '${raw['name'] ?? ''}'.trim();
    items.add(
      TaskItem(
        name: name.isEmpty ? 'Untitled card ${i + 1}' : name,
        cmds: _readCmds(raw['cmd'], i),
        args: _readArgs(raw['args'], i),
        cwd: raw['cwd'] == null ? null : '${raw['cwd']}',
      ),
    );
  }
  return items;
}

List<String> _readCmds(Object? raw, int index) {
  if (raw == null) return const [];
  if (raw is List) {
    return raw
        .map((e) => '$e'.trim())
        .where((e) => e.isNotEmpty)
        .toList(growable: false);
  }
  return ['$raw'.trim()].where((e) => e.isNotEmpty).toList(growable: false);
}

List<CardArg> _readArgs(Object? raw, int index) {
  if (raw == null) return const [];
  if (raw is! Map) {
    throw FormatException(
      'config.yaml entry #${index + 1}: "args" must be a "key: value" map.',
    );
  }
  final args = <CardArg>[];
  raw.forEach((key, value) {
    final name = '$key'.trim();
    if (!_argKeyPattern.hasMatch(name)) {
      throw FormatException(
        'config.yaml entry #${index + 1}: argument "$name" may only contain '
        'letters, digits and underscores.',
      );
    }
    args.add(CardArg(key: name, value: _argValue(value)));
  });
  return args;
}

final _argKeyPattern = RegExp(r'^\w+$');

Object _argValue(Object? raw) {
  if (raw == null) return '';
  if (raw is bool || raw is int) return raw;
  return '$raw';
}

/// Loads `config.yaml`, watches it for external edits, and writes card edits
/// back while preserving comments / formatting (via `yaml_edit`).
class ConfigStore extends ChangeNotifier {
  ConfigStore(this.paths);

  final AppPaths paths;

  List<TaskItem> items = const [];
  String? error;
  DateTime? syncedAt;
  String _contentHash = '';
  Timer? _watchTimer;

  Future<void> start() async {
    await reload(force: true);
    _watchTimer = Timer.periodic(
      const Duration(milliseconds: 800),
      (_) => reload(),
    );
  }

  @override
  void dispose() {
    _watchTimer?.cancel();
    super.dispose();
  }

  /// Re-reads the file. Cheap no-op when the content did not change, so it is
  /// safe to call from a polling timer.
  Future<void> reload({bool force = false}) async {
    String text;
    try {
      text = await paths.configFile.readAsString();
    } catch (e) {
      if (error != 'Cannot read config.yaml: $e') {
        error = 'Cannot read config.yaml: $e';
        notifyListeners();
      }
      return;
    }
    final hash = _hash(text);
    if (!force && hash == _contentHash) return;
    _contentHash = hash;
    try {
      items = parseTaskItems(text);
      error = null;
      syncedAt = DateTime.now();
    } catch (e) {
      error = 'Cannot parse config.yaml (still showing the last good '
          'version): $e';
    }
    notifyListeners();
  }

  TaskItem? findByName(String name) {
    for (final item in items) {
      if (item.name == name) return item;
    }
    return null;
  }

  /// Writes [updated] into the card currently named [originalName].
  ///
  /// The file is re-read right before editing so that concurrent external
  /// edits are not silently overwritten with a stale snapshot.
  Future<TaskItem> saveItem(String originalName, TaskItem updated) async {
    final text = await paths.configFile.readAsString();
    final current = parseTaskItems(text);
    final index = current.indexWhere((e) => e.name == originalName);
    if (index < 0) {
      throw Exception(
        'Card "$originalName" is no longer in config.yaml (it may have been '
        'edited externally). Nothing was saved.',
      );
    }
    if (updated.name != originalName &&
        current.any((e) => e.name == updated.name)) {
      throw Exception('There already is a card named "${updated.name}".');
    }

    final editor = YamlEditor(text);
    editor.update([index, 'name'], updated.name);
    final cmds = updated.cmds.where((e) => e.trim().isNotEmpty).toList();
    _writeCmds(editor, index, cmds);

    _writeArgs(editor, index, current[index].args, updated.args);

    final cwd = updated.cwd?.trim();
    if (cwd == null || cwd.isEmpty) {
      if (_has(editor, [index, 'cwd'])) editor.remove([index, 'cwd']);
    } else {
      editor.update([index, 'cwd'], cwd);
    }

    final newText = editor.toString();
    await paths.configFile.writeAsString(newText, flush: true);
    // Remember our own write so the watcher does not treat it as an external
    // change and rebuild the grid (which would also close nothing but flicker).
    _contentHash = _hash(newText);
    items = parseTaskItems(newText);
    error = null;
    syncedAt = DateTime.now();
    notifyListeners();
    return items[index];
  }

  /// Writes `cmd` without flattening the YAML shape: a card that used a block
  /// list keeps one, and an unchanged number of commands is rewritten command
  /// by command so that commented-out lines between them survive.
  static void _writeCmds(YamlEditor editor, int index, List<String> cmds) {
    final node = editor.parseAt(
      [index, 'cmd'],
      orElse: () => wrapAsYamlNode(null),
    );
    if (node is YamlList && node.nodes.length == cmds.length) {
      for (var i = 0; i < cmds.length; i++) {
        editor.update([index, 'cmd', i], cmds[i]);
      }
      return;
    }
    editor.update(
      [index, 'cmd'],
      node is! YamlList && cmds.length == 1
          ? cmds.first
          : wrapAsYamlNode(cmds, collectionStyle: CollectionStyle.BLOCK),
    );
  }

  /// Writes `args` one key at a time so that untouched arguments keep their
  /// position and any comment written next to them.
  static void _writeArgs(
    YamlEditor editor,
    int index,
    List<CardArg> previous,
    List<CardArg> updated,
  ) {
    final wanted = <String, Object>{
      for (final arg in updated) arg.key: arg.value,
    };
    if (wanted.isEmpty) {
      if (_has(editor, [index, 'args'])) editor.remove([index, 'args']);
      return;
    }
    if (!_has(editor, [index, 'args'])) {
      editor.update([
        index,
        'args',
      ], wrapAsYamlNode(wanted, collectionStyle: CollectionStyle.BLOCK));
      return;
    }
    for (final arg in previous) {
      if (!wanted.containsKey(arg.key)) {
        editor.remove([index, 'args', arg.key]);
      }
    }
    for (final entry in wanted.entries) {
      editor.update([index, 'args', entry.key], entry.value);
    }
  }

  static bool _has(YamlEditor editor, List<Object> path) =>
      editor.parseAt(path, orElse: () => wrapAsYamlNode(null)).value != null;

  static String _hash(String text) => '${text.length}:${text.hashCode}';
}
