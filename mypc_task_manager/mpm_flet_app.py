"""MyPC Task Manager - Flet implementation (port of main.dart)."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime

import marioflet as mf
from watchdog.events import FileSystemEvent
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from mpm_flet_config import ArgKind
from mpm_flet_config import CardArg
from mpm_flet_config import ConfigStore
from mpm_flet_config import TaskItem
from mpm_flet_dialogs import AppSettingsDialog
from mpm_flet_dialogs import CardSettingsDialog
from mpm_flet_paths import AppPaths
from mpm_flet_paths import AppSettings
from mpm_flet_process import CardRun
from mpm_flet_process import ProcessController

mf.set_fonts(
    ui="HarmonyOS Sans SC Medium",
    mono="Paper Mono Medium",
    ui_fallbacks=["HarmonyOS Sans SC"],
    mono_fallbacks=["Paper Mono"],
)

CARD_MIN_WIDTH = 300
PROCESS_POLL_INTERVAL = 0.7


class _SettingsEventHandler(FileSystemEventHandler):
    """Turns watchdog events for the settings file into one callback."""

    def __init__(self, target, on_change) -> None:
        super().__init__()
        self._target = os.path.normcase(os.path.abspath(str(target)))
        self._on_change = on_change

    def on_any_event(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        paths = (
            getattr(event, "src_path", ""),
            getattr(event, "dest_path", ""),
        )
        for path in paths:
            if path and os.path.normcase(os.path.abspath(path)) == self._target:
                self._on_change()
                return


def _hhmm(value: datetime) -> str:
    return value.strftime("%H:%M")


def _hhmmss(value: datetime) -> str:
    return value.strftime("%H:%M:%S")


class MpmApp:
    """Card grid + header/footer, rebuilt whenever config or runs change."""

    def __init__(self, page: mf.Page, paths: AppPaths) -> None:
        self.page = page
        self.paths = paths
        self.settings = AppSettings(paths)
        self.config = ConfigStore(paths)
        self.procs = ProcessController(paths, self.settings)
        self.dark = False
        self.c = mf.LIGHT_COLORS
        self._loop: asyncio.AbstractEventLoop | None = None
        self._config_changed = asyncio.Event()
        self._watcher: Observer | None = None

        # Header
        self.count_text = mf.Text(
            "", size=mf.FONT_SIZE_XS, color=self.c.muted_foreground
        )
        self.running_pill_text = mf.Text(
            "",
            size=mf.FONT_SIZE_XS2,
            color=self.c.success,
            weight=mf.FontWeight.BOLD,
        )
        self.running_pill = mf.Badge(
            visible=False,
            content=self.running_pill_text,
            bgcolor=mf.Colors.with_opacity(0.14, self.c.success),
            color=self.c.success,
        )
        # Banner / body
        self.banner_text = mf.Text("", size=mf.FONT_SIZE_XS)
        self.banner = mf.Container(
            visible=False,
            padding=mf.Padding.symmetric(
                horizontal=mf.SPACE_4, vertical=mf.SPACE_2
            ),
            content=mf.Alert(
                variant=mf.AlertVariant.DESTRUCTIVE,
                icon=mf.LucideIcons.CIRCLE_ALERT,
                title="Configuration error",
                description=self.banner_text,
            ),
        )
        self.empty_text = mf.Text(
            "No cards in the settings file yet.", size=mf.FONT_SIZE_SM
        )
        self.empty_box = mf.Container(
            expand=True,
            alignment=mf.Alignment.CENTER,
            visible=False,
            content=self.empty_text,
        )
        self.cards_column = mf.Column(
            expand=True,
            scroll=mf.ScrollMode.ALWAYS,
            spacing=mf.SPACE_3,
        )
        self.grid = mf.Container(
            expand=True,
            padding=mf.Padding.only(
                left=mf.SPACE_4,
                top=mf.SPACE_3,
                right=mf.SPACE_4,
                bottom=mf.SPACE_3,
            ),
            content=self.cards_column,
        )
        # Orphan bar + footer
        self.orphan_row = mf.Row(spacing=mf.SPACE_2, wrap=True)
        self.orphan_icon = mf.Icon(
            mf.LucideIcons.TRIANGLE_ALERT,
            size=mf.ICON_SIZE_SM,
            color=self.c.destructive,
        )
        self.orphan_bar = mf.Container(
            visible=False,
            bgcolor=mf.Colors.with_opacity(0.14, self.c.destructive),
            padding=mf.Padding.symmetric(
                horizontal=mf.SPACE_4, vertical=mf.SPACE_2
            ),
            content=mf.Row(
                [self.orphan_icon, self.orphan_row], spacing=mf.SPACE_2
            ),
        )
        self.footer_state = mf.Text(
            "", size=mf.FONT_SIZE_XS, color=self.c.muted_foreground, max_lines=1
        )

    # ------------------------------------------------------------------- boot

    def boot(self) -> None:
        self.page.title = "MyPC Task Manager"
        self.page.theme = mf.PageTheme(
            color_scheme_seed=self.c.primary,
            font_family=mf.ui_font() or None,
            use_material3=True,
        )
        self.page.theme_mode = mf.ThemeMode.LIGHT
        self.page.padding = 0
        self.page.spacing = 0

        self.settings.load()
        self.procs.init()
        self.config.reload(force=True)

        self.page.add(self._build_root())
        self.page.on_resize = lambda e: self.render()
        self.render()

    def _build_root(self) -> mf.ShadcnTheme:
        return mf.ShadcnTheme(
            expand=True,
            content=mf.Container(
                expand=True,
                bgcolor=self.c.secondary,
                content=mf.Column(
                    [
                        self._build_header(),
                        mf.Separator(
                            thickness=mf.BORDER_WIDTH,
                            margin=0,
                            color=self.c.border,
                        ),
                        self.banner,
                        self.grid,
                        self.empty_box,
                        self.orphan_bar,
                        mf.Separator(
                            thickness=mf.BORDER_WIDTH,
                            margin=0,
                            color=self.c.border,
                        ),
                        self._build_footer(),
                    ],
                    spacing=0,
                    expand=True,
                ),
            ),
        )

    def _apply_palette(self) -> None:
        self.c = mf.DARK_COLORS if self.dark else mf.LIGHT_COLORS
        self.count_text.color = self.c.muted_foreground
        self.running_pill_text.color = self.c.success
        self.running_pill.bgcolor = mf.Colors.with_opacity(
            0.14, self.c.success
        )
        self.running_pill.color = self.c.success
        self.orphan_bar.bgcolor = mf.Colors.with_opacity(
            0.14, self.c.destructive
        )
        self.orphan_icon.color = self.c.destructive
        self.footer_state.color = self.c.muted_foreground

    def toggle_theme(self) -> None:
        self.dark = not self.dark
        self._apply_palette()
        self.page.theme_mode = (
            mf.ThemeMode.DARK if self.dark else mf.ThemeMode.LIGHT
        )
        self.page.controls.clear()
        self.page.add(self._build_root())
        self.render()

    def _notify_config_changed(self) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(self._config_changed.set)

    def _start_watcher(self) -> None:
        data_dir = self.paths.data_dir
        data_dir.mkdir(parents=True, exist_ok=True)
        handler = _SettingsEventHandler(
            self.paths.settings_path, self._notify_config_changed
        )
        observer = Observer()
        observer.schedule(handler, str(data_dir), recursive=False)
        observer.start()
        self._watcher = observer

    def _stop_watcher(self) -> None:
        observer = self._watcher
        self._watcher = None
        if observer is None:
            return
        observer.stop()
        observer.join(timeout=2)

    async def ticker(self) -> None:
        """Syncs the grid with settings edits (watchdog) and process state."""
        self._loop = asyncio.get_running_loop()
        try:
            self._start_watcher()
        except Exception:  # noqa: BLE001 - keep running without file events
            self._watcher = None
        try:
            while True:
                config_event = False
                try:
                    await asyncio.wait_for(
                        self._config_changed.wait(),
                        timeout=PROCESS_POLL_INTERVAL,
                    )
                    self._config_changed.clear()
                    config_event = True
                except asyncio.TimeoutError:
                    pass
                try:
                    config_changed = config_event and self.config.reload()
                    procs_changed = self.procs.poll()
                    if config_changed or procs_changed:
                        self.render()
                except Exception:  # noqa: BLE001 - the session may be gone
                    return
        finally:
            self._stop_watcher()

    # ------------------------------------------------------------- chrome

    def _build_header(self) -> mf.Control:
        return mf.Container(
            bgcolor=self.c.background,
            padding=mf.Padding.only(
                left=mf.SPACE_4,
                top=mf.SPACE_2,
                right=mf.SPACE_3,
                bottom=mf.SPACE_2,
            ),
            content=mf.Row(
                [
                    mf.Icon(
                        mf.LucideIcons.LAYOUT_DASHBOARD,
                        size=mf.ICON_SIZE_MD,
                        color=(
                            self.c.foreground if self.dark else self.c.primary
                        ),
                    ),
                    mf.Text(
                        "MyPC Task Manager",
                        size=mf.FONT_SIZE_MD,
                        weight=mf.FontWeight.BOLD,
                    ),
                    self.count_text,
                    self.running_pill,
                    mf.Container(expand=True),
                    mf.Button(
                        key="header:open-config",
                        content="Open data",
                        leading=mf.LucideIcons.FOLDER_OPEN,
                        variant=mf.ButtonVariant.GHOST,
                        size=mf.ButtonSize.SM,
                        on_click=lambda e: self.open_data_file(),
                    ),
                    mf.IconButton(
                        key="header:theme",
                        icon=(
                            mf.LucideIcons.SUN
                            if self.dark
                            else mf.LucideIcons.MOON
                        ),
                        variant=mf.ButtonVariant.GHOST,
                        icon_size=mf.ICON_SIZE_SM,
                        hover_bgcolor=self.c.accent,
                        on_click=lambda e: self.toggle_theme(),
                    ),
                    mf.IconButton(
                        key="header:settings",
                        icon=mf.LucideIcons.SETTINGS,
                        variant=mf.ButtonVariant.GHOST,
                        icon_size=mf.ICON_SIZE_SM,
                        hover_bgcolor=self.c.accent,
                        on_click=lambda e: self.open_settings(),
                    ),
                ],
                spacing=mf.SPACE_2,
            ),
        )

    def _build_footer(self) -> mf.Control:
        self.footer_state.max_lines = 1
        self.footer_state.overflow = mf.TextOverflow.ELLIPSIS
        return mf.Container(
            padding=mf.Padding.symmetric(
                horizontal=mf.SPACE_4, vertical=mf.SPACE_2
            ),
            content=mf.Row([self.footer_state], spacing=mf.SPACE_1),
        )

    # ---------------------------------------------------------------- cards

    def render(self) -> None:
        items = self.config.items
        self.count_text.value = f"{len(items)} cards"
        running = len(self.procs.runs)
        self.running_pill.visible = running > 0
        self.running_pill_text.value = f"{running} running"

        self.banner.visible = self.config.error is not None
        self.banner_text.value = self.config.error or ""

        self.empty_box.visible = not items
        self.grid.visible = bool(items)
        cols, card_width = self._card_layout()
        columns: list[list[mf.Control]] = [[] for _ in range(cols)]
        column_heights = [0.0] * cols
        for item in items:
            run = self.procs.run_for(item.name)
            error = self.procs.error_for(item.name)
            index = min(range(cols), key=lambda i: column_heights[i])
            columns[index].append(
                self._build_card(item, run, error, card_width)
            )
            column_heights[index] += (
                self._estimate_card_height(item, error) + mf.SPACE_3
            )
        self.cards_column.controls = [
            mf.Row(
                [
                    mf.Column(
                        controls,
                        width=card_width,
                        spacing=mf.SPACE_3,
                        tight=True,
                    )
                    for controls in columns
                ],
                spacing=mf.SPACE_3,
                vertical_alignment=mf.CrossAxisAlignment.START,
            )
        ]
        self._render_orphans(items)

        synced = self.config.synced_at
        if self.procs.last_error:
            self.footer_state.value = self.procs.last_error
            self.footer_state.color = self.c.destructive
        elif synced is not None:
            self.footer_state.value = f"auto-synced {_hhmmss(synced)}"
            self.footer_state.color = self.c.muted_foreground
        else:
            self.footer_state.value = ""
        self.page.update()

    def _render_orphans(self, items: list[TaskItem]) -> None:
        orphans = self.procs.orphans({item.name for item in items})
        self.orphan_bar.visible = bool(orphans)
        controls: list[mf.Control] = []
        if orphans:
            controls.append(
                mf.Text(
                    f"{len(orphans)} running session(s) without a matching card:",
                    size=mf.FONT_SIZE_XS,
                    color=self.c.destructive,
                )
            )
            for name in orphans:
                controls.append(
                    mf.Button(
                        content=f"Stop {name}",
                        variant=mf.ButtonVariant.OUTLINE,
                        size=mf.ButtonSize.SM,
                        on_click=lambda e, name=name: self.stop_card(name),
                    )
                )
        self.orphan_row.controls = controls

    @staticmethod
    def _estimate_card_height(
        item: TaskItem, error: str | None
    ) -> float:
        height = 120.0
        if error is not None:
            height += 24.0
        for arg in item.args:
            height += 40.0 if arg.kind is ArgKind.TOGGLE else 68.0
        return height

    def _card_layout(self) -> tuple[int, float]:
        page_width = float(self.page.width or 1180)
        usable = max(
            240.0,
            page_width - 2 * mf.SPACE_4 - mf.SCROLLBAR_GUTTER,
        )
        cols = max(
            1,
            int((usable + mf.SPACE_3) // (CARD_MIN_WIDTH + mf.SPACE_3)),
        )
        card_width = (usable - (cols - 1) * mf.SPACE_3) / cols
        return cols, card_width

    def _build_card(
        self,
        item: TaskItem,
        run: CardRun | None,
        error: str | None,
        card_width: float,
    ) -> mf.Control:
        running = run is not None
        body: list[mf.Control] = [
            mf.Row(
                [
                    mf.Text(
                        item.name,
                        size=mf.FONT_SIZE_MD,
                        weight=mf.FontWeight.BOLD,
                        max_lines=2,
                        overflow=mf.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                    self._status_pill(running),
                ],
                spacing=mf.SPACE_2,
                vertical_alignment=mf.CrossAxisAlignment.START,
                alignment=mf.MainAxisAlignment.SPACE_BETWEEN,
            )
        ]
        meta = self._meta(error)
        if meta is not None:
            body.append(meta)
        body.extend(self._arg_tuners(item))
        body.append(
            mf.Row(
                [
                    self._run_button(item, running),
                    self._info_control(item, run),
                    mf.IconButton(
                        key=f"settings:{item.name}",
                        icon=mf.LucideIcons.SETTINGS,
                        variant=mf.ButtonVariant.OUTLINE,
                        icon_size=mf.ICON_SIZE_SM,
                        color=self.c.foreground,
                        hover_color=self.c.foreground,
                        on_click=lambda e, item=item: (
                            self.open_card_settings(item)
                        ),
                    ),
                ],
                spacing=mf.SPACE_2,
            )
        )
        return mf.Card(
            width=card_width,
            padding=mf.Padding.all(mf.SPACE_3),
            content=mf.Column(
                body,
                spacing=mf.SPACE_2,
                tight=True,
                horizontal_alignment=mf.CrossAxisAlignment.STRETCH,
            ),
        )

    def _arg_tuners(self, item: TaskItem) -> list[mf.Control]:
        controls: list[mf.Control] = []
        for arg in item.args:
            key = f"arg:{item.name}:{arg.key}"
            kind = arg.kind
            if kind is ArgKind.TOGGLE:
                controls.append(
                    mf.Row(
                        [
                            mf.Text(
                                arg.key,
                                size=mf.FONT_SIZE_XS,
                                color=self.c.muted_foreground,
                                expand=True,
                            ),
                            mf.Switch(
                                key=key,
                                value=bool(arg.value),
                                on_change=lambda e, name=item.name, arg_key=arg.key, kind_=kind: self._on_arg_change(
                                    name, arg_key, kind_, e.control.value
                                ),
                            ),
                        ],
                        spacing=mf.SPACE_2,
                        vertical_alignment=mf.CrossAxisAlignment.CENTER,
                    )
                )
                continue
            keyboard = (
                mf.KeyboardType.NUMBER
                if kind is ArgKind.NUMBER
                else mf.KeyboardType.TEXT
            )
            controls.append(
                mf.Input(
                    key=key,
                    label=arg.key,
                    value=arg.text,
                    keyboard_type=keyboard,
                    on_change=lambda e, name=item.name, arg_key=arg.key, kind_=kind: self._on_arg_change(
                        name, arg_key, kind_, e.control.value
                    ),
                )
            )
        return controls

    def _on_arg_change(
        self, card_name: str, arg_key: str, kind: ArgKind, value
    ) -> None:
        current = self.config.find_by_name(card_name)
        if current is None:
            return
        if kind is ArgKind.TOGGLE:
            typed: object = bool(value)
        elif kind is ArgKind.NUMBER:
            text = str(value or "").strip()
            if not text.lstrip("-").isdigit() or text == "-":
                return
            typed = int(text)
        else:
            typed = str(value or "")
        args = [
            CardArg(
                key=arg.key,
                value=typed if arg.key == arg_key else arg.value,
            )
            for arg in current.args
        ]
        updated = TaskItem(
            name=current.name,
            cmds=list(current.cmds),
            args=args,
            cwd=current.cwd,
        )
        try:
            self.config.save_item(current.name, updated)
        except Exception as exc:  # noqa: BLE001 - shown in footer
            self.footer_state.value = str(exc)
            self.footer_state.color = self.c.destructive
            try:
                self.footer_state.update()
            except RuntimeError:
                pass

    def _status_pill(self, running: bool) -> mf.Control:
        # Opaque label on a light tint: the old 75%-opacity grey on a 12% tint
        # of itself was too close to its own background to read comfortably.
        color = self.c.success if running else self.c.muted_foreground
        return mf.Badge(
            content=mf.Row(
                [
                    mf.Container(
                        width=6, height=6, border_radius=3, bgcolor=color
                    ),
                    mf.Text(
                        "running" if running else "stopped",
                        size=mf.FONT_SIZE_XS,
                        color=color,
                        weight=mf.FontWeight.BOLD,
                    ),
                ],
                spacing=mf.SPACE_1,
                tight=True,
            ),
            bgcolor=mf.Colors.with_opacity(0.14 if not running else 0.12, color),
            color=color,
        )

    def _run_button(self, item: TaskItem, running: bool) -> mf.Control:
        if running:
            return mf.Button(
                key=f"run:{item.name}",
                content="Stop",
                leading=mf.LucideIcons.SQUARE,
                variant=mf.ButtonVariant.DESTRUCTIVE,
                expand=True,
                on_click=lambda e, item=item: self.stop_card(item.name),
            )
        return mf.Button(
            key=f"run:{item.name}",
            content="Run",
            leading=mf.LucideIcons.PLAY,
            variant=mf.ButtonVariant.PRIMARY,
            expand=True,
            on_click=lambda e, item=item: self.run_card(item),
        )

    def _meta(self, error: str | None) -> mf.Control | None:
        if error is not None:
            return mf.Row(
                [
                    mf.Icon(
                        mf.LucideIcons.CIRCLE_ALERT,
                        size=mf.ICON_SIZE_SM,
                        color=self.c.destructive,
                    ),
                    mf.Text(
                        error,
                        size=mf.FONT_SIZE_XS,
                        color=self.c.destructive,
                        max_lines=1,
                        overflow=mf.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                ],
                spacing=mf.SPACE_1,
            )
        return None

    def _info_control(
        self, item: TaskItem, run: CardRun | None
    ) -> mf.Control:
        popover: mf.Popover
        popover = mf.Popover(
            key=f"info-popover:{item.name}",
            content=mf.IconButton(
                key=f"info:{item.name}",
                icon=mf.LucideIcons.INFO,
                variant=mf.ButtonVariant.OUTLINE,
                icon_size=mf.ICON_SIZE_SM,
                color=self.c.foreground,
                hover_color=self.c.foreground,
                on_click=lambda e: self._toggle_popover(popover),
            ),
            popover=self._info_popover_content(item, run),
        )
        return popover

    def _toggle_popover(self, popover: mf.Popover) -> None:
        popover.open = not popover.open
        popover.update()

    def _preview_commands(self, item: TaskItem) -> str:
        args = item.arg_values
        lines: list[str] = []
        for raw in item.cmds:
            try:
                lines.append(self.procs.expand(raw, args).strip())
            except Exception as exc:  # noqa: BLE001 - shown in preview
                lines.append(raw)
                lines.append(f"! {exc}")
        return "\n".join(lines) if lines else "(no commands)"

    def _preview_cwd(self, item: TaskItem) -> str:
        if not item.cwd:
            return "—"
        try:
            return self.procs.expand(item.cwd, item.arg_values).strip()
        except Exception:  # noqa: BLE001 - keep the raw value visible
            return item.cwd

    def _info_popover_content(
        self, item: TaskItem, run: CardRun | None
    ) -> mf.Control:
        since_text = _hhmm(run.started_at) if run is not None else "—"
        pid_text = run.pid_text if run is not None else "—"
        return mf.Container(
            width=360,
            content=mf.Column(
                [
                    mf.Textarea(
                        key=f"info:commands:{item.name}",
                        label="Preview commands",
                        value=self._preview_commands(item),
                        read_only=True,
                        mono=True,
                        resizable=False,
                        min_height=84,
                        max_height=180,
                    ),
                    mf.Input(
                        key=f"info:cwd:{item.name}",
                        label="Working directory",
                        value=self._preview_cwd(item),
                        read_only=True,
                    ),
                    mf.Row(
                        [
                            mf.Input(
                                key=f"info:since:{item.name}",
                                label="Run since",
                                value=since_text,
                                read_only=True,
                                expand=True,
                            ),
                            mf.Input(
                                key=f"info:pid:{item.name}",
                                label="PID",
                                value=pid_text,
                                read_only=True,
                                expand=True,
                            ),
                        ],
                        spacing=mf.SPACE_2,
                    ),
                ],
                spacing=mf.SPACE_2,
                tight=True,
                horizontal_alignment=mf.CrossAxisAlignment.STRETCH,
            ),
        )

    # --------------------------------------------------------------- actions

    def run_card(self, item: TaskItem) -> None:
        latest = self.config.find_by_name(item.name) or item
        self.procs.start(latest)
        self.render()

    def stop_card(self, name: str) -> None:
        self.procs.stop(name)
        self.render()

    def open_data_file(self) -> None:
        try:
            os.startfile(str(self.paths.settings_path))
        except OSError:
            pass

    def save_card(self, original: TaskItem, updated: TaskItem) -> TaskItem:
        was_running = self.procs.run_for(original.name) is not None
        saved = self.config.save_item(original.name, updated)
        if was_running and saved.name != original.name:
            self.procs.rename(original.name, saved.name)
        self.render()
        return saved

    def open_card_settings(self, item: TaskItem) -> None:
        latest = self.config.find_by_name(item.name) or item
        self.page.show_dialog(
            CardSettingsDialog(
                page=self.page,
                item=latest,
                running=self.procs.run_for(latest.name) is not None,
                settings_path=str(self.paths.settings_path),
                expander=self.procs.expand,
                on_save=lambda updated, item=latest: self.save_card(item, updated),
                dark=self.dark,
            )
        )

    def open_settings(self) -> None:
        self.page.show_dialog(
            AppSettingsDialog(
                self.page, self.settings, self.paths, dark=self.dark
            )
        )


def main(page: mf.Page) -> None:
    app = MpmApp(page, AppPaths.resolve())
    app.boot()
    page.run_task(app.ticker)
