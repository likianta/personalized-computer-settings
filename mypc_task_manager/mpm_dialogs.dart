import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'mpm_config.dart';
import 'mpm_paths.dart';

const _mono = TextStyle(fontFamily: 'Consolas', fontSize: 12, height: 1.45);

/// The Settings entry of a card: edits name / commands / cwd / vars and writes
/// them straight back to `config.yaml`.
class CardSettingsDialog extends StatefulWidget {
  const CardSettingsDialog({
    super.key,
    required this.item,
    required this.running,
    required this.configPath,
    required this.expander,
    required this.onSave,
  });

  final TaskItem item;
  final bool running;
  final String configPath;
  final Future<String> Function(String expr, Map<String, String> vars) expander;
  final Future<TaskItem> Function(TaskItem updated) onSave;

  @override
  State<CardSettingsDialog> createState() => _CardSettingsDialogState();
}

class _VarRow {
  _VarRow(String key, String value)
    : keyCtrl = TextEditingController(text: key),
      valueCtrl = TextEditingController(text: value);

  final TextEditingController keyCtrl;
  final TextEditingController valueCtrl;

  void dispose() {
    keyCtrl.dispose();
    valueCtrl.dispose();
  }
}

class _CardSettingsDialogState extends State<CardSettingsDialog> {
  late final TextEditingController _nameCtrl;
  late final TextEditingController _cmdCtrl;
  late final TextEditingController _cwdCtrl;
  late final List<_VarRow> _vars;

  Timer? _previewTimer;
  List<String> _preview = const [];
  String? _previewError;
  String? _error;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _nameCtrl = TextEditingController(text: widget.item.name);
    _cmdCtrl = TextEditingController(text: widget.item.cmds.join('\n'));
    _cwdCtrl = TextEditingController(text: widget.item.cwd ?? '');
    _vars = [
      for (final entry in widget.item.vars.entries)
        _VarRow(entry.key, entry.value),
    ];
    for (final ctrl in [_nameCtrl, _cmdCtrl, _cwdCtrl]) {
      ctrl.addListener(_schedulePreview);
    }
    _schedulePreview();
  }

  @override
  void dispose() {
    _previewTimer?.cancel();
    _nameCtrl.dispose();
    _cmdCtrl.dispose();
    _cwdCtrl.dispose();
    for (final row in _vars) {
      row.dispose();
    }
    super.dispose();
  }

  Map<String, String> _collectVars() {
    final out = <String, String>{};
    for (final row in _vars) {
      final key = row.keyCtrl.text.trim();
      if (key.isEmpty) continue;
      out[key] = row.valueCtrl.text.trim();
    }
    return out;
  }

  void _schedulePreview() {
    _previewTimer?.cancel();
    _previewTimer = Timer(const Duration(milliseconds: 250), _refreshPreview);
  }

  Future<void> _refreshPreview() async {
    final vars = _collectVars();
    final lines = <String>[];
    String? failure;
    for (final line in _cmdCtrl.text.split('\n')) {
      final trimmed = line.trim();
      if (trimmed.isEmpty) continue;
      try {
        lines.add(await widget.expander(trimmed, vars));
      } catch (e) {
        failure = '$e';
        lines.add(trimmed);
      }
    }
    final cwd = _cwdCtrl.text.trim();
    if (cwd.isNotEmpty) {
      try {
        lines.add('cwd: ${await widget.expander(cwd, vars)}');
      } catch (e) {
        failure ??= '$e';
      }
    }
    if (!mounted) return;
    setState(() {
      _preview = lines;
      _previewError = failure;
    });
  }

  Future<void> _save() async {
    final name = _nameCtrl.text.trim();
    final cmds = _cmdCtrl.text
        .split('\n')
        .map((e) => e.trim())
        .where((e) => e.isNotEmpty)
        .toList();
    if (name.isEmpty) {
      setState(() => _error = '卡片名称不能为空。');
      return;
    }
    if (cmds.isEmpty) {
      setState(() => _error = '至少需要一条命令。');
      return;
    }
    final vars = _collectVars();
    final invalidKey = vars.keys.firstWhere(
      (e) => !RegExp(r'^\w+$').hasMatch(e),
      orElse: () => '',
    );
    if (invalidKey.isNotEmpty) {
      setState(() => _error = '变量名「$invalidKey」只能包含字母、数字和下划线。');
      return;
    }
    final rawKeys = _vars
        .map((e) => e.keyCtrl.text.trim())
        .where((e) => e.isNotEmpty)
        .toList();
    if (rawKeys.length != rawKeys.toSet().length) {
      setState(() => _error = '变量名重复。');
      return;
    }

    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await widget.onSave(
        TaskItem(
          name: name,
          cmds: cmds,
          cwd: _cwdCtrl.text.trim().isEmpty ? null : _cwdCtrl.text.trim(),
          vars: vars,
        ),
      );
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) {
        setState(() {
          _saving = false;
          _error = '$e';
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return AlertDialog(
      title: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('Card settings'),
          const SizedBox(height: 2),
          Text(
            '写回 ${widget.configPath}',
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
        ],
      ),
      content: SizedBox(
        width: 660,
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              if (widget.running)
                _Hint(
                  icon: Icons.info_outline,
                  text: '这张卡片正在运行：修改会立刻写入 config.yaml，但需要 Stop 后重新 Run 才会生效。',
                ),
              TextField(
                key: const ValueKey('card-settings:name'),
                controller: _nameCtrl,
                decoration: const InputDecoration(
                  labelText: 'Name',
                  isDense: true,
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                key: const ValueKey('card-settings:commands'),
                controller: _cmdCtrl,
                minLines: 3,
                maxLines: 10,
                style: _mono,
                decoration: const InputDecoration(
                  labelText: 'Commands',
                  helperText: '一行一条命令，按顺序执行；支持 <strun> <bore> <python> 等占位符',
                  alignLabelWithHint: true,
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                key: const ValueKey('card-settings:cwd'),
                controller: _cwdCtrl,
                style: _mono,
                decoration: const InputDecoration(
                  labelText: 'Working directory',
                  hintText: r'e.g. <likianta>/temp/2026-12',
                  isDense: true,
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 16),
              Row(
                children: [
                  Text('Variables', style: theme.textTheme.labelLarge),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      '在命令和目录里用 {name} 引用',
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ),
                  TextButton.icon(
                    onPressed: () {
                      setState(() => _vars.add(_VarRow('', '')));
                    },
                    icon: const Icon(Icons.add, size: 16),
                    label: const Text('Add'),
                  ),
                ],
              ),
              if (_vars.isEmpty)
                Text(
                  '（无变量）',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
              for (var i = 0; i < _vars.length; i++)
                Padding(
                  padding: const EdgeInsets.only(bottom: 6),
                  child: Row(
                    children: [
                      SizedBox(
                        width: 150,
                        child: TextField(
                          key: ValueKey('card-settings:var-key:$i'),
                          controller: _vars[i].keyCtrl,
                          style: _mono,
                          onChanged: (_) => _schedulePreview(),
                          decoration: const InputDecoration(
                            hintText: 'dir',
                            isDense: true,
                            border: OutlineInputBorder(),
                          ),
                        ),
                      ),
                      const Padding(
                        padding: EdgeInsets.symmetric(horizontal: 8),
                        child: Text('='),
                      ),
                      Expanded(
                        child: TextField(
                          key: ValueKey('card-settings:var-value:$i'),
                          controller: _vars[i].valueCtrl,
                          style: _mono,
                          onChanged: (_) => _schedulePreview(),
                          decoration: const InputDecoration(
                            hintText: r'<likianta>/temp/2026-12',
                            isDense: true,
                            border: OutlineInputBorder(),
                          ),
                        ),
                      ),
                      IconButton(
                        tooltip: 'Remove',
                        onPressed: () {
                          setState(() {
                            _vars.removeAt(i).dispose();
                          });
                          _schedulePreview();
                        },
                        icon: const Icon(Icons.remove_circle_outline, size: 18),
                      ),
                    ],
                  ),
                ),
              const SizedBox(height: 8),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: theme.colorScheme.surfaceContainerHighest,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Resolved preview',
                      style: theme.textTheme.labelSmall?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                    const SizedBox(height: 4),
                    if (_preview.isEmpty)
                      Text('（空）', style: _mono)
                    else
                      for (final line in _preview) Text(line, style: _mono),
                    if (_previewError != null)
                      Padding(
                        padding: const EdgeInsets.only(top: 6),
                        child: Text(
                          _previewError!,
                          style: _mono.copyWith(color: theme.colorScheme.error),
                        ),
                      ),
                  ],
                ),
              ),
              if (_error != null)
                Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: Text(
                    _error!,
                    style: TextStyle(color: theme.colorScheme.error),
                  ),
                ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          key: const ValueKey('card-settings:cancel'),
          onPressed: _saving ? null : () => Navigator.of(context).pop(),
          child: const Text('Cancel'),
        ),
        FilledButton(
          key: const ValueKey('card-settings:save'),
          onPressed: _saving ? null : _save,
          child: _saving
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Text('Save'),
        ),
      ],
    );
  }
}

/// Global preferences that do not belong to a single card.
class AppSettingsDialog extends StatefulWidget {
  const AppSettingsDialog({
    super.key,
    required this.settings,
    required this.paths,
  });

  final AppSettings settings;
  final AppPaths paths;

  @override
  State<AppSettingsDialog> createState() => _AppSettingsDialogState();
}

class _AppSettingsDialogState extends State<AppSettingsDialog> {
  late final TextEditingController _secretCtrl;
  late final TextEditingController _ipCtrl;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _secretCtrl = TextEditingController(text: widget.settings.boreSecret);
    _ipCtrl = TextEditingController(text: widget.settings.boreIp);
  }

  @override
  void dispose() {
    _secretCtrl.dispose();
    _ipCtrl.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() => _saving = true);
    await widget.settings.update(secret: _secretCtrl.text, ip: _ipCtrl.text);
    if (mounted) Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return AlertDialog(
      title: const Text('Settings'),
      content: SizedBox(
        width: 620,
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                key: const ValueKey('app-settings:secret'),
                controller: _secretCtrl,
                style: _mono,
                decoration: const InputDecoration(
                  labelText: 'bore secret (for <bore>)',
                  helperText: '留空则使用环境变量 BORE_SECRET',
                  isDense: true,
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                key: const ValueKey('app-settings:ip'),
                controller: _ipCtrl,
                style: _mono,
                decoration: const InputDecoration(
                  labelText: 'bore relay host',
                  isDense: true,
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 20),
              Text('Files', style: theme.textTheme.labelLarge),
              const SizedBox(height: 6),
              _PathLine(label: 'config.yaml', path: widget.paths.configPath),
              _PathLine(label: 'run state', path: widget.paths.statePath),
              _PathLine(label: 'log', path: widget.paths.logPath),
              _PathLine(
                label: 'these settings',
                path: widget.paths.appSettingsPath,
              ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          key: const ValueKey('app-settings:cancel'),
          onPressed: _saving ? null : () => Navigator.of(context).pop(),
          child: const Text('Cancel'),
        ),
        FilledButton(
          key: const ValueKey('app-settings:save'),
          onPressed: _saving ? null : _save,
          child: const Text('Save'),
        ),
      ],
    );
  }
}

class _PathLine extends StatelessWidget {
  const _PathLine({required this.label, required this.path});

  final String label;
  final String path;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 110,
            child: Text(
              label,
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
          ),
          Expanded(child: SelectableText(path, style: _mono)),
        ],
      ),
    );
  }
}

class _Hint extends StatelessWidget {
  const _Hint({required this.icon, required this.text});

  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      decoration: BoxDecoration(
        color: theme.colorScheme.secondaryContainer,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 16, color: theme.colorScheme.onSecondaryContainer),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              text,
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSecondaryContainer,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
