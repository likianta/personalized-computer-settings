import 'dart:io';

import 'package:flutter/foundation.dart' show kDebugMode;
import 'package:marionette_flutter/marionette_flutter.dart';
import 'package:marionette_material/marionette_material.dart';
import 'package:material_ui/material_ui.dart';

import 'mpm_config.dart';
import 'mpm_dialogs.dart';
import 'mpm_paths.dart';
import 'mpm_process.dart';

void main() {
  if (kDebugMode) {
    // Lets the marionette MCP bridge drive this app while developing.
    MarionetteBinding.ensureInitialized(
      const MarionetteConfiguration().withMaterialUi(),
    );
  } else {
    WidgetsFlutterBinding.ensureInitialized();
  }
  runApp(MpmApp(paths: AppPaths.resolve()));
}

const _monoStyle = TextStyle(
  fontFamily: 'Consolas',
  fontSize: 11.5,
  height: 1.45,
);

class MpmApp extends StatefulWidget {
  const MpmApp({super.key, required this.paths});

  final AppPaths paths;

  @override
  State<MpmApp> createState() => _MpmAppState();
}

class _MpmAppState extends State<MpmApp> {
  late final AppSettings _settings;
  late final ConfigStore _config;
  late final ProcessController _procs;

  /// [showDialog] must run below [MaterialApp] (it needs MaterialLocalizations),
  /// but this state lives above it - so we route dialogs through the navigator.
  final _navigatorKey = GlobalKey<NavigatorState>();

  bool _booted = false;
  String? _bootError;

  @override
  void initState() {
    super.initState();
    _settings = AppSettings(widget.paths);
    _config = ConfigStore(widget.paths);
    _procs = ProcessController(paths: widget.paths, settings: _settings);
    _boot();
  }

  Future<void> _boot() async {
    try {
      await _settings.load();
      await _procs.init();
      await _config.start();
    } catch (e) {
      _bootError = '$e';
    }
    if (mounted) setState(() => _booted = true);
  }

  @override
  void dispose() {
    _config.dispose();
    _procs.dispose();
    _settings.dispose();
    super.dispose();
  }

  Future<TaskItem> _saveCard(TaskItem original, TaskItem updated) async {
    final wasRunning = _procs.runFor(original.name) != null;
    final saved = await _config.saveItem(original.name, updated);
    if (wasRunning && saved.name != original.name) {
      await _procs.rename(original.name, saved.name);
    }
    return saved;
  }

  Future<void> _openCardSettings(TaskItem item) async {
    final context = _navigatorKey.currentContext;
    if (context == null) return;
    await showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (context) => CardSettingsDialog(
        item: item,
        running: _procs.runFor(item.name) != null,
        configPath: widget.paths.configPath,
        expander: _procs.expand,
        onSave: (updated) => _saveCard(item, updated),
      ),
    );
  }

  Future<void> _openAppSettings() async {
    final context = _navigatorKey.currentContext;
    if (context == null) return;
    await showDialog<void>(
      context: context,
      builder: (context) =>
          AppSettingsDialog(settings: _settings, paths: widget.paths),
    );
  }

  void _openConfigFile() {
    try {
      Process.run('explorer', [widget.paths.configPath]);
    } catch (_) {
      // opening the file is a convenience only
    }
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'MyPC Task Manager',
      navigatorKey: _navigatorKey,
      debugShowCheckedModeBanner: false,
      theme: _buildTheme(Brightness.light),
      darkTheme: _buildTheme(Brightness.dark),
      home: Scaffold(
        body: SafeArea(
          child: ListenableBuilder(
            listenable: Listenable.merge([_config, _procs, _settings]),
            builder: (context, _) {
              if (!_booted) {
                return const Center(child: CircularProgressIndicator());
              }
              return Column(
                children: [
                  _buildHeader(context),
                  if (_config.error != null) _buildErrorBanner(context),
                  Expanded(child: _buildBody(context)),
                  _buildOrphanBar(context),
                  _buildFooter(context),
                ],
              );
            },
          ),
        ),
      ),
    );
  }

  Widget _buildHeader(BuildContext context) {
    final theme = Theme.of(context);
    final running = _procs.runs.length;
    return Container(
      padding: const EdgeInsets.fromLTRB(16, 10, 12, 10),
      decoration: BoxDecoration(
        border: Border(
          bottom: BorderSide(color: theme.colorScheme.outlineVariant),
        ),
      ),
      child: Row(
        children: [
          Icon(
            Icons.dashboard_customize_outlined,
            size: 20,
            color: theme.colorScheme.primary,
          ),
          const SizedBox(width: 8),
          Text(
            'MyPC Task Manager',
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(width: 12),
          Text(
            '${_config.items.length} cards',
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
          if (running > 0) ...[
            const SizedBox(width: 10),
            _Pill(color: _green(theme), label: '$running running'),
          ],
          const Spacer(),
          TextButton.icon(
            key: const ValueKey('header:reload'),
            onPressed: () => _config.reload(force: true),
            icon: const Icon(Icons.refresh, size: 16),
            label: const Text('Reload config'),
          ),
          TextButton.icon(
            key: const ValueKey('header:open-config'),
            onPressed: _openConfigFile,
            icon: const Icon(Icons.folder_open_outlined, size: 16),
            label: const Text('Open config'),
          ),
          IconButton(
            key: const ValueKey('header:settings'),
            tooltip: 'Settings',
            onPressed: _openAppSettings,
            icon: const Icon(Icons.settings_outlined, size: 18),
          ),
        ],
      ),
    );
  }

  Widget _buildErrorBanner(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      width: double.infinity,
      color: theme.colorScheme.errorContainer,
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
      child: Row(
        children: [
          Icon(
            Icons.error_outline,
            size: 16,
            color: theme.colorScheme.onErrorContainer,
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              _config.error!,
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onErrorContainer,
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildBody(BuildContext context) {
    if (_bootError != null) {
      return Center(child: Text('Failed to start: $_bootError'));
    }
    if (_config.items.isEmpty) {
      return Center(
        child: Text(
          'No cards in config.yaml yet.',
          style: Theme.of(context).textTheme.bodyMedium,
        ),
      );
    }
    return GridView.builder(
      padding: const EdgeInsets.fromLTRB(16, 14, 16, 14),
      gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
        maxCrossAxisExtent: 430,
        mainAxisExtent: 226,
        crossAxisSpacing: 12,
        mainAxisSpacing: 12,
      ),
      itemCount: _config.items.length,
      itemBuilder: (context, index) {
        final item = _config.items[index];
        final run = _procs.runFor(item.name);
        return _TaskCard(
          item: item,
          run: run,
          error: _procs.errorFor(item.name),
          onRun: () => _procs.start(item),
          onStop: () => _procs.stop(item.name),
          onSettings: () => _openCardSettings(item),
        );
      },
    );
  }

  Widget _buildOrphanBar(BuildContext context) {
    final orphans = _procs.orphans(_config.items.map((e) => e.name));
    if (orphans.isEmpty) return const SizedBox.shrink();
    final theme = Theme.of(context);
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
      color: theme.colorScheme.tertiaryContainer,
      child: Row(
        children: [
          Icon(
            Icons.warning_amber_rounded,
            size: 16,
            color: theme.colorScheme.onTertiaryContainer,
          ),
          const SizedBox(width: 8),
          Text(
            '${orphans.length} running session(s) without a matching card:',
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onTertiaryContainer,
            ),
          ),
          const SizedBox(width: 8),
          for (final name in orphans)
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: OutlinedButton(
                onPressed: () => _procs.stop(name),
                style: OutlinedButton.styleFrom(
                  visualDensity: VisualDensity.compact,
                  padding: const EdgeInsets.symmetric(horizontal: 10),
                  minimumSize: const Size(0, 28),
                ),
                child: Text('Stop $name', maxLines: 1),
              ),
            ),
          const Spacer(),
        ],
      ),
    );
  }

  Widget _buildFooter(BuildContext context) {
    final theme = Theme.of(context);
    final synced = _config.syncedAt;
    final small = theme.textTheme.bodySmall?.copyWith(
      fontSize: 11,
      color: theme.colorScheme.onSurfaceVariant,
    );
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
      decoration: BoxDecoration(
        border: Border(
          top: BorderSide(color: theme.colorScheme.outlineVariant),
        ),
      ),
      child: Row(
        children: [
          Icon(
            Icons.description_outlined,
            size: 13,
            color: theme.colorScheme.onSurfaceVariant,
          ),
          const SizedBox(width: 5),
          Flexible(
            flex: 4,
            child: Tooltip(
              message: widget.paths.configPath,
              child: Text(
                widget.paths.configPath,
                style: small,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ),
          const SizedBox(width: 14),
          Icon(
            Icons.save_outlined,
            size: 13,
            color: theme.colorScheme.onSurfaceVariant,
          ),
          const SizedBox(width: 5),
          Flexible(
            flex: 4,
            child: Tooltip(
              message: widget.paths.statePath,
              child: Text(
                widget.paths.statePath,
                style: small,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ),
          const Spacer(),
          if (_procs.lastError != null)
            Flexible(
              flex: 5,
              child: Tooltip(
                message: _procs.lastError!,
                child: Text(
                  _procs.lastError!,
                  style: small?.copyWith(color: theme.colorScheme.error),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            )
          else if (_procs.notice != null)
            Flexible(
              flex: 5,
              child: Tooltip(
                message: _procs.notice!,
                child: Text(
                  _procs.notice!,
                  style: small,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            )
          else if (synced != null)
            Text('auto-synced ${_hhmmss(synced)}', style: small),
        ],
      ),
    );
  }
}

class _TaskCard extends StatelessWidget {
  const _TaskCard({
    required this.item,
    required this.run,
    required this.error,
    required this.onRun,
    required this.onStop,
    required this.onSettings,
  });

  final TaskItem item;
  final CardRun? run;
  final String? error;
  final VoidCallback onRun;
  final VoidCallback onStop;
  final VoidCallback onSettings;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final running = run != null;
    return Container(
      padding: const EdgeInsets.fromLTRB(14, 12, 10, 12),
      decoration: BoxDecoration(
        color: scheme.surfaceContainerLow,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(
          color: running
              ? _green(theme).withValues(alpha: 0.45)
              : scheme.outlineVariant,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Text(
                  item.name,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.w600,
                    height: 1.25,
                  ),
                ),
              ),
              const SizedBox(width: 6),
              _StatusPill(running: running),
            ],
          ),
          const SizedBox(height: 8),
          Expanded(
            child: Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
              decoration: BoxDecoration(
                color: scheme.surfaceContainerHighest,
                borderRadius: BorderRadius.circular(8),
              ),
              child: SingleChildScrollView(
                child: Text(
                  item.cmdText,
                  style: _monoStyle.copyWith(color: scheme.onSurfaceVariant),
                ),
              ),
            ),
          ),
          const SizedBox(height: 6),
          SizedBox(height: 16, child: _meta(theme)),
          const SizedBox(height: 6),
          Row(
            children: [
              Expanded(
                child: running
                    ? FilledButton.icon(
                        key: ValueKey('run:${item.name}'),
                        onPressed: onStop,
                        style: FilledButton.styleFrom(
                          backgroundColor: scheme.error,
                          foregroundColor: scheme.onError,
                          minimumSize: const Size.fromHeight(34),
                          visualDensity: VisualDensity.compact,
                        ),
                        icon: const Icon(Icons.stop_rounded, size: 16),
                        label: const Text('Stop'),
                      )
                    : FilledButton.icon(
                        key: ValueKey('run:${item.name}'),
                        onPressed: onRun,
                        style: FilledButton.styleFrom(
                          backgroundColor: scheme.secondaryContainer,
                          foregroundColor: scheme.onSecondaryContainer,
                          minimumSize: const Size.fromHeight(34),
                          visualDensity: VisualDensity.compact,
                        ),
                        icon: const Icon(Icons.play_arrow_rounded, size: 16),
                        label: const Text('Run'),
                      ),
              ),
              const SizedBox(width: 8),
              IconButton.outlined(
                key: ValueKey('settings:${item.name}'),
                tooltip: 'Settings',
                onPressed: onSettings,
                visualDensity: VisualDensity.compact,
                icon: const Icon(Icons.settings_outlined, size: 16),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _meta(ThemeData theme) {
    final small = theme.textTheme.bodySmall?.copyWith(
      fontSize: 11,
      color: theme.colorScheme.onSurfaceVariant,
    );
    if (error != null) {
      return Tooltip(
        message: error!,
        child: Row(
          children: [
            Icon(Icons.error_outline, size: 13, color: theme.colorScheme.error),
            const SizedBox(width: 4),
            Expanded(
              child: Text(
                error!,
                style: small?.copyWith(color: theme.colorScheme.error),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
      );
    }
    final run = this.run;
    if (run != null) {
      return Text(
        'since ${_hhmm(run.startedAt)} · pid ${run.pidText}',
        style: small,
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
      );
    }
    return Text(
      item.cwd == null ? '—' : 'cwd ${item.cwd}',
      style: small,
      maxLines: 1,
      overflow: TextOverflow.ellipsis,
    );
  }
}

class _StatusPill extends StatelessWidget {
  const _StatusPill({required this.running});

  final bool running;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = running
        ? _green(theme)
        : theme.colorScheme.onSurfaceVariant.withValues(alpha: 0.75);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 6,
            height: 6,
            decoration: BoxDecoration(color: color, shape: BoxShape.circle),
          ),
          const SizedBox(width: 5),
          Text(
            running ? 'running' : 'stopped',
            style: theme.textTheme.labelSmall?.copyWith(
              color: color,
              fontWeight: FontWeight.w600,
              fontSize: 10.5,
            ),
          ),
        ],
      ),
    );
  }
}

class _Pill extends StatelessWidget {
  const _Pill({required this.color, required this.label});

  final Color color;
  final String label;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Text(
        label,
        style: Theme.of(context).textTheme.labelSmall
            ?.copyWith(color: color, fontWeight: FontWeight.w600),
      ),
    );
  }
}

Color _green(ThemeData theme) => theme.brightness == Brightness.dark
    ? const Color(0xFF4ADE80)
    : const Color(0xFF15803D);

String _hhmm(DateTime time) =>
    '${time.hour.toString().padLeft(2, '0')}:${time.minute.toString().padLeft(2, '0')}';

String _hhmmss(DateTime time) =>
    '${_hhmm(time)}:${time.second.toString().padLeft(2, '0')}';

ThemeData _buildTheme(Brightness brightness) {
  final scheme = ColorScheme.fromSeed(
    seedColor: const Color(0xFF2F6FED),
    brightness: brightness,
  );
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    fontFamily: 'Segoe UI',
    visualDensity: VisualDensity.compact,
    scaffoldBackgroundColor: scheme.surface,
    tooltipTheme: const TooltipThemeData(
      waitDuration: Duration(milliseconds: 400),
    ),
  );
}
