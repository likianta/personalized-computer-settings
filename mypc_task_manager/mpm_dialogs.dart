import 'dart:async';
import 'dart:io';

import 'package:material_ui/material_ui.dart';

import 'mpm_config.dart';
import 'mpm_paths.dart';

const _mono = TextStyle(fontFamily: 'Consolas', fontSize: 12, height: 1.45);

final _argKeyPattern = RegExp(r'^\w+$');

/// One row of the arguments editor.
///
/// The control that is rendered depends on [kind], which comes from the YAML
/// type of the value in `config.yaml` (see [CardArg.kind]).
class _ArgRow {
  _ArgRow(CardArg arg)
    : keyCtrl = TextEditingController(text: arg.key),
      textCtrl = TextEditingController(text: arg.text),
      kind = arg.kind,
      toggle = arg.value is bool ? arg.value as bool : false;

  final TextEditingController keyCtrl;
  final TextEditingController textCtrl;
  final ArgKind kind;
  bool toggle;

  String get key => keyCtrl.text.trim();
  String get text => kind == ArgKind.toggle ? '$toggle' : textCtrl.text.trim();

  /// The typed value written back to `config.yaml`.
  Object typedValue() {
    if (kind == ArgKind.toggle) return toggle;
    if (kind == ArgKind.number) return int.tryParse(text) ?? text;
    return text;
  }

  void dispose() {
    keyCtrl.dispose();
    textCtrl.dispose();
  }
}

/// The Settings entry of a card: edits name / args / commands / cwd and writes
/// them straight back to `config.yaml`.
///
/// The `args` map is the schema of this form: every entry becomes one field,
/// and its value type decides the widget (text, number, switch or path).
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
  final Future<String> Function(String expr, Map<String, String> args) expander;
  final Future<TaskItem> Function(TaskItem updated) onSave;

  @override
  State<CardSettingsDialog> createState() => _CardSettingsDialogState();
}

class _CardSettingsDialogState extends State<CardSettingsDialog> {
  late final TextEditingController _nameCtrl;
  late final TextEditingController _cmdCtrl;
  late final TextEditingController _cwdCtrl;
  late final List<_ArgRow> _args;

  Timer? _previewTimer;
  List<String> _preview = const [];
  List<String> _unresolved = const [];
  String? _previewError;
  String? _error;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _nameCtrl = TextEditingController(text: widget.item.name);
    _cmdCtrl = TextEditingController(text: widget.item.cmds.join('\n'));
    _cwdCtrl = TextEditingController(text: widget.item.cwd ?? '');
    _args = [for (final arg in widget.item.args) _ArgRow(arg)];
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
    for (final row in _args) {
      row.dispose();
    }
    super.dispose();
  }

  Map<String, String> _collectArgs() {
    final out = <String, String>{};
    for (final row in _args) {
      if (row.key.isEmpty) continue;
      out[row.key] = row.text;
    }
    return out;
  }

  void _schedulePreview() {
    _previewTimer?.cancel();
    _previewTimer = Timer(const Duration(milliseconds: 250), _refreshPreview);
  }

  Future<void> _refreshPreview() async {
    final args = _collectArgs();
    final lines = <String>[];
    final unresolved = <String>{};
    String? failure;

    Future<void> resolve(String raw) async {
      try {
        final resolved = await widget.expander(raw, args);
        lines.add(resolved);
        for (final match in RegExp(r'\$(\w+)').allMatches(resolved)) {
          final name = match.group(1)!;
          if (!args.containsKey(name)) unresolved.add(name);
        }
      } catch (e) {
        failure ??= '$e';
        lines.add(raw);
      }
    }

    for (final line in _cmdCtrl.text.split('\n')) {
      final trimmed = line.trim();
      if (trimmed.isEmpty) continue;
      await resolve(trimmed);
    }
    final cwd = _cwdCtrl.text.trim();
    if (cwd.isNotEmpty) {
      try {
        lines.add('cwd: ${await widget.expander(cwd, args)}');
      } catch (e) {
        failure ??= '$e';
      }
    }
    if (!mounted) return;
    setState(() {
      _preview = lines;
      _previewError = failure;
      _unresolved = unresolved.toList();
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
      setState(() => _error = 'Card name must not be empty.');
      return;
    }
    if (cmds.isEmpty) {
      setState(() => _error = 'At least one command is required.');
      return;
    }

    final args = <CardArg>[];
    for (final row in _args) {
      final key = row.key;
      if (key.isEmpty) continue;
      if (!_argKeyPattern.hasMatch(key)) {
        setState(
          () => _error =
              'Argument name "$key" may only contain letters, digits and '
              'underscores.',
        );
        return;
      }
      if (row.kind == ArgKind.number && int.tryParse(row.text) == null) {
        setState(() => _error = 'Argument "$key" must be a whole number.');
        return;
      }
      args.add(CardArg(key: key, value: row.typedValue()));
    }
    final keys = args.map((e) => e.key).toList();
    if (keys.length != keys.toSet().length) {
      setState(() => _error = 'Duplicate argument name.');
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
          args: args,
          cwd: _cwdCtrl.text.trim().isEmpty ? null : _cwdCtrl.text.trim(),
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

  /// Asks Windows for a folder and rewrites `C:\Likianta\...` to the
  /// `<likianta>/...` form used by config.yaml.
  Future<void> _browse(_ArgRow row) async {
    final picked = await _pickFolder(row.textCtrl.text.trim());
    if (picked == null || picked.isEmpty || !mounted) return;
    setState(() {
      row.textCtrl.text = _toConfigPath(picked);
    });
    _schedulePreview();
  }

  static String _toConfigPath(String path) {
    var out = path.replaceAll(r'\', '/');
    final lower = out.toLowerCase();
    if (lower == 'c:/likianta' || lower.startsWith('c:/likianta/')) {
      out = '<likianta>${out.substring(11)}';
    }
    return out;
  }

  static Future<String?> _pickFolder(String initial) async {
    const script = r'''
Add-Type -AssemblyName System.Windows.Forms
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.Description = 'Select a folder'
if ($env:MPM_INITIAL_PATH) { $dialog.SelectedPath = $env:MPM_INITIAL_PATH }
if ($dialog.ShowDialog() -eq 'OK') { [Console]::Out.Write($dialog.SelectedPath) }
''';
    try {
      final result = await Process.run(
        'powershell',
        ['-NoProfile', '-STA', '-Command', script],
        environment: {'MPM_INITIAL_PATH': initial.isEmpty ? '' : initial},
      );
      return '${result.stdout}'.trim();
    } catch (_) {
      return null;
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
            'Writes back to ${widget.configPath}',
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
        ],
      ),
      content: SizedBox(
        width: 680,
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              if (widget.running)
                _Hint(
                  icon: Icons.info_outline,
                  text:
                      'This card is running: the change is written to '
                      'config.yaml right away, but you need to Stop and Run '
                      'again for it to take effect.',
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
              const SizedBox(height: 16),
              _sectionHeader(
                theme,
                'Arguments',
                'referenced in commands as \$name',
                trailing: TextButton.icon(
                  key: const ValueKey('card-settings:arg-add'),
                  onPressed: () {
                    setState(() {
                      _args.add(_ArgRow(const CardArg(key: '', value: '')));
                    });
                    _schedulePreview();
                  },
                  icon: const Icon(Icons.add, size: 16),
                  label: const Text('Add'),
                ),
              ),
              if (_args.isEmpty)
                Text(
                  '(none - add one to turn the value into a field)',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
              for (var i = 0; i < _args.length; i++) _buildArgRow(theme, i),
              const SizedBox(height: 16),
              TextField(
                key: const ValueKey('card-settings:commands'),
                controller: _cmdCtrl,
                minLines: 3,
                maxLines: 10,
                style: _mono,
                decoration: const InputDecoration(
                  labelText: 'Commands',
                  helperText:
                      'One command per line, run in order. Supports \$args and '
                      '<strun> <bore> <python> ... placeholders',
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
              const SizedBox(height: 12),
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
                      Text('(empty)', style: _mono)
                    else
                      for (final line in _preview)
                        SelectableText(line, style: _mono),
                    if (_unresolved.isNotEmpty)
                      Padding(
                        padding: const EdgeInsets.only(top: 6),
                        child: Text(
                          'Not declared in Arguments, so kept literally: '
                          '${_unresolved.map((e) => '\$$e').join(', ')}',
                          style: _mono.copyWith(
                            color: theme.colorScheme.tertiary,
                          ),
                        ),
                      ),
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

  Widget _sectionHeader(
    ThemeData theme,
    String title,
    String hint, {
    Widget? trailing,
  }) {
    return Row(
      children: [
        Text(title, style: theme.textTheme.labelLarge),
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            hint,
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
        ),
        ?trailing,
      ],
    );
  }

  Widget _buildArgRow(ThemeData theme, int index) {
    final row = _args[index];
    return Padding(
      padding: const EdgeInsets.only(top: 6),
      child: Row(
        children: [
          SizedBox(
            width: 150,
            child: TextField(
              key: ValueKey('card-settings:arg-key:$index'),
              controller: row.keyCtrl,
              style: _mono,
              onChanged: (_) => _schedulePreview(),
              decoration: const InputDecoration(
                hintText: 'port',
                isDense: true,
                border: OutlineInputBorder(),
              ),
            ),
          ),
          const Padding(
            padding: EdgeInsets.symmetric(horizontal: 8),
            child: Text('='),
          ),
          Expanded(child: _buildArgValue(theme, row, index)),
          IconButton(
            key: ValueKey('card-settings:arg-remove:$index'),
            tooltip: 'Remove',
            onPressed: () {
              setState(() {
                _args.removeAt(index).dispose();
              });
              _schedulePreview();
            },
            icon: const Icon(Icons.remove_circle_outline, size: 18),
          ),
        ],
      ),
    );
  }

  Widget _buildArgValue(ThemeData theme, _ArgRow row, int index) {
    switch (row.kind) {
      case ArgKind.toggle:
        return Align(
          alignment: Alignment.centerLeft,
          child: Switch(
            key: ValueKey('card-settings:arg-toggle:$index'),
            value: row.toggle,
            onChanged: (value) {
              setState(() => row.toggle = value);
              _schedulePreview();
            },
          ),
        );
      case ArgKind.number:
        return TextField(
          key: ValueKey('card-settings:arg-value:$index'),
          controller: row.textCtrl,
          style: _mono,
          keyboardType: TextInputType.number,
          onChanged: (_) => _schedulePreview(),
          decoration: InputDecoration(
            hintText: '2163',
            helperText: 'number',
            isDense: true,
            border: const OutlineInputBorder(),
          ),
        );
      case ArgKind.path:
        return Row(
          children: [
            Expanded(
              child: TextField(
                key: ValueKey('card-settings:arg-value:$index'),
                controller: row.textCtrl,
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
              key: ValueKey('card-settings:arg-browse:$index'),
              tooltip: 'Pick a folder',
              onPressed: () => _browse(row),
              icon: const Icon(Icons.folder_open_outlined, size: 18),
            ),
          ],
        );
      case ArgKind.text:
        return TextField(
          key: ValueKey('card-settings:arg-value:$index'),
          controller: row.textCtrl,
          style: _mono,
          onChanged: (_) => _schedulePreview(),
          decoration: InputDecoration(
            hintText: 'value',
            helperText: 'text',
            isDense: true,
            border: const OutlineInputBorder(),
          ),
        );
    }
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
                  helperText: 'Leave empty to use the BORE_SECRET env variable',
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
