import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:yaml/yaml.dart';
import 'package:yaml_edit/yaml_edit.dart';

import 'mpm_paths.dart';

/// One card in `config.yaml`.
///
/// Schema (compatible with the old Python app, `vars` is new):
/// ```yaml
/// - name: Temp Share Anything (Localhost)
///   cmd: dufs -A -p 2007 {dir}      # string, or a list of strings
///   cwd: <likianta>                 # optional
///   vars:                           # optional, referenced as {key}
///     dir: <likianta>/temp/2026-12
/// ```
class TaskItem {
  const TaskItem({
    required this.name,
    required this.cmds,
    this.cwd,
    this.vars = const {},
  });

  final String name;
  final List<String> cmds;
  final String? cwd;
  final Map<String, String> vars;

  String get cmdText => cmds.join('\n');
}

List<TaskItem> parseTaskItems(String text) {
  final doc = loadYaml(text);
  if (doc == null) return const [];
  if (doc is! YamlList) {
    throw const FormatException('config.yaml 的顶层必须是一个卡片列表（- name: ...）');
  }
  final items = <TaskItem>[];
  for (var i = 0; i < doc.nodes.length; i++) {
    final raw = doc.nodes[i].value;
    if (raw is! Map) {
      throw FormatException('config.yaml 第 ${i + 1} 项不是一个 map');
    }
    final name = '${raw['name'] ?? ''}'.trim();
    items.add(
      TaskItem(
        name: name.isEmpty ? '未命名卡片 ${i + 1}' : name,
        cmds: _readCmds(raw['cmd']),
        cwd: raw['cwd'] == null ? null : '${raw['cwd']}',
        vars: _readVars(raw['vars']),
      ),
    );
  }
  return items;
}

List<String> _readCmds(Object? raw) {
  if (raw == null) return const [];
  if (raw is List) {
    return raw
        .map((e) => '$e'.trim())
        .where((e) => e.isNotEmpty)
        .toList(growable: false);
  }
  return ['$raw'.trim()].where((e) => e.isNotEmpty).toList(growable: false);
}

Map<String, String> _readVars(Object? raw) {
  if (raw is! Map) return const {};
  final out = <String, String>{};
  raw.forEach((key, value) {
    if (value == null) return;
    out['$key'] = '$value';
  });
  return out;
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
      if (error != '无法读取 config.yaml：$e') {
        error = '无法读取 config.yaml：$e';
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
      error = 'config.yaml 解析失败（仍显示上一次可用配置）：$e';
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
      throw Exception('卡片「$originalName」已不在 config.yaml 里（可能被外部修改），本次保存已取消。');
    }
    if (updated.name != originalName &&
        current.any((e) => e.name == updated.name)) {
      throw Exception('已存在同名卡片「${updated.name}」，请换一个名字。');
    }

    final editor = YamlEditor(text);
    editor.update([index, 'name'], updated.name);
    final cmds = updated.cmds.where((e) => e.trim().isNotEmpty).toList();
    if (cmds.length == 1) {
      editor.update([index, 'cmd'], cmds.first);
    } else {
      editor.update([
        index,
        'cmd',
      ], wrapAsYamlNode(cmds, collectionStyle: CollectionStyle.BLOCK));
    }

    final cwd = updated.cwd?.trim();
    if (cwd == null || cwd.isEmpty) {
      if (editor.parseAt([
            index,
            'cwd',
          ], orElse: () => wrapAsYamlNode(null)).value !=
          null) {
        editor.remove([index, 'cwd']);
      }
    } else {
      editor.update([index, 'cwd'], cwd);
    }

    if (updated.vars.isEmpty) {
      if (editor.parseAt([
            index,
            'vars',
          ], orElse: () => wrapAsYamlNode(null)).value !=
          null) {
        editor.remove([index, 'vars']);
      }
    } else {
      editor.update([
        index,
        'vars',
      ], wrapAsYamlNode(updated.vars, collectionStyle: CollectionStyle.BLOCK));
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

  static String _hash(String text) => '${text.length}:${text.hashCode}';
}
