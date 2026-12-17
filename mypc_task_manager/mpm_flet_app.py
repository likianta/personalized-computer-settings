"""MyPC Task Manager - Flet implementation (port of main.dart)."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime

import flet as ft

from mpm_flet_config import ConfigStore, TaskItem
from mpm_flet_dialogs import AppSettingsDialog, CardSettingsDialog
from mpm_flet_paths import AppPaths, AppSettings
from mpm_flet_process import CardRun, ProcessController

MONO = "Consolas"
MUTED = ft.Colors.ON_SURFACE_VARIANT
GREEN = ft.Colors.GREEN_700
CARD_MAX_WIDTH = 430
CARD_HEIGHT = 226
POLL_INTERVAL = 0.7


def _hhmm(value: datetime) -> str:
    return value.strftime("%H:%M")


def _hhmmss(value: datetime) -> str:
    return value.strftime("%H:%M:%S")


class MpmApp:
    """Card grid + header/footer, rebuilt whenever config or runs change."""

    def __init__(self, page: ft.Page, paths: AppPaths) -> None:
        self.page = page
        self.paths = paths
        self.settings = AppSettings(paths)
        self.config = ConfigStore(paths)
        self.procs = ProcessController(paths, self.settings)

        # Header
        self.count_text = ft.Text("", size=11, color=MUTED)
        self.running_pill_text = ft.Text("", size=10.5, color=GREEN, weight=ft.FontWeight.BOLD)
        self.running_pill = ft.Container(
            visible=False,
            padding=ft.Padding.symmetric(horizontal=9, vertical=3),
            border_radius=20,
            bgcolor=ft.Colors.with_opacity(0.14, GREEN),
            content=self.running_pill_text,
        )
        # Banner / body
        self.banner_text = ft.Text("", size=11, color=ft.Colors.ON_ERROR_CONTAINER)
        self.banner = ft.Container(
            visible=False,
            bgcolor=ft.Colors.ERROR_CONTAINER,
            padding=ft.Padding.symmetric(horizontal=16, vertical=8),
            content=ft.Row(
                [
                    ft.Icon(ft.Icons.ERROR_OUTLINE, size=16, color=ft.Colors.ON_ERROR_CONTAINER),
                    self.banner_text,
                ],
                spacing=8,
            ),
        )
        self.empty_text = ft.Text("No cards in the settings file yet.", size=13)
        self.empty_box = ft.Container(
            expand=True,
            alignment=ft.Alignment.CENTER,
            visible=False,
            content=self.empty_text,
        )
        self.grid = ft.GridView(
            expand=True,
            max_extent=CARD_MAX_WIDTH,
            child_aspect_ratio=CARD_MAX_WIDTH / CARD_HEIGHT,
            spacing=12,
            run_spacing=12,
            padding=ft.Padding.only(left=16, top=14, right=16, bottom=14),
        )
        # Orphan bar + footer
        self.orphan_row = ft.Row(spacing=6, wrap=True)
        self.orphan_bar = ft.Container(
            visible=False,
            bgcolor=ft.Colors.TERTIARY_CONTAINER,
            padding=ft.Padding.symmetric(horizontal=16, vertical=6),
            content=ft.Row(
                [
                    ft.Icon(
                        ft.Icons.WARNING_AMBER_ROUNDED,
                        size=16,
                        color=ft.Colors.ON_TERTIARY_CONTAINER,
                    ),
                    self.orphan_row,
                ],
                spacing=8,
            ),
        )
        self.footer_state = ft.Text("", size=11, color=MUTED, max_lines=1)

    # ------------------------------------------------------------------- boot

    def boot(self) -> None:
        self.page.title = "MyPC Task Manager"
        self.page.theme = ft.Theme(
            color_scheme_seed="#2F6FED", font_family="Segoe UI", use_material3=True
        )
        self.page.padding = 0
        self.page.spacing = 0
        self.page.window.width = 1180
        self.page.window.height = 820
        self.page.window.min_width = 720
        self.page.window.min_height = 480

        self.settings.load()
        self.procs.init()
        self.config.reload(force=True)

        self.page.add(
            ft.Column(
                [
                    self._build_header(),
                    self.banner,
                    self.grid,
                    self.empty_box,
                    self.orphan_bar,
                    self._build_footer(),
                ],
                spacing=0,
                expand=True,
            )
        )
        self.render()

    async def ticker(self) -> None:
        """Keeps the grid in sync with config.yaml and the running processes."""
        while True:
            await asyncio.sleep(POLL_INTERVAL)
            try:
                config_changed = self.config.reload()
                procs_changed = self.procs.poll()
                if config_changed or procs_changed:
                    self.render()
            except Exception:  # noqa: BLE001 - the session may be gone
                return

    # ------------------------------------------------------------- chrome

    def _build_header(self) -> ft.Control:
        return ft.Container(
            padding=ft.Padding.only(left=16, top=10, right=12, bottom=10),
            border=ft.Border.only(bottom=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
            content=ft.Row(
                [
                    ft.Icon(
                        ft.Icons.DASHBOARD_CUSTOMIZE_OUTLINED, size=20, color=ft.Colors.PRIMARY
                    ),
                    ft.Text("MyPC Task Manager", size=15, weight=ft.FontWeight.BOLD),
                    self.count_text,
                    self.running_pill,
                    ft.Container(expand=True),
                    ft.TextButton(
                        key="header:reload",
                        content="Reload",
                        icon=ft.Icons.REFRESH,
                        tooltip="Re-read the settings file",
                        on_click=lambda e: self.reload_settings(),
                    ),
                    ft.TextButton(
                        key="header:open-config",
                        content="Open data",
                        icon=ft.Icons.FOLDER_OPEN_OUTLINED,
                        tooltip=str(self.paths.settings_path),
                        on_click=lambda e: self.open_data_file(),
                    ),
                    ft.IconButton(
                        key="header:settings",
                        icon=ft.Icons.SETTINGS_OUTLINED,
                        icon_size=18,
                        tooltip="Settings",
                        on_click=lambda e: self.open_settings(),
                    ),
                ],
                spacing=8,
            ),
        )

    def _build_footer(self) -> ft.Control:
        small = ft.TextStyle(size=11, color=MUTED)
        self.footer_state.max_lines = 1
        self.footer_state.overflow = ft.TextOverflow.ELLIPSIS
        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=16, vertical=6),
            border=ft.Border.only(top=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
            content=ft.Row(
                [
                    ft.Icon(ft.Icons.DESCRIPTION_OUTLINED, size=13, color=MUTED),
                    ft.Text(
                        str(self.paths.settings_path),
                        style=small,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        tooltip=str(self.paths.settings_path),
                        expand=3,
                    ),
                    ft.Icon(ft.Icons.SAVE_OUTLINED, size=13, color=MUTED),
                    ft.Text(
                        str(self.paths.state_path),
                        style=small,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        tooltip=str(self.paths.state_path),
                        expand=3,
                    ),
                    ft.Container(width=12),
                    self.footer_state,
                ],
                spacing=5,
            ),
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
        self.grid.controls = [
            self._build_card(item, self.procs.run_for(item.name), self.procs.error_for(item.name))
            for item in items
        ]
        self._render_orphans(items)

        synced = self.config.synced_at
        if self.procs.last_error:
            self.footer_state.value = self.procs.last_error
            self.footer_state.color = ft.Colors.ERROR
            self.footer_state.tooltip = self.procs.last_error
        elif synced is not None:
            self.footer_state.value = f"auto-synced {_hhmmss(synced)}"
            self.footer_state.color = MUTED
            self.footer_state.tooltip = None
        else:
            self.footer_state.value = ""
        self.page.update()

    def _render_orphans(self, items: list[TaskItem]) -> None:
        orphans = self.procs.orphans({item.name for item in items})
        self.orphan_bar.visible = bool(orphans)
        controls: list[ft.Control] = []
        if orphans:
            controls.append(
                ft.Text(
                    f"{len(orphans)} running session(s) without a matching card:",
                    size=11,
                    color=ft.Colors.ON_TERTIARY_CONTAINER,
                )
            )
            for name in orphans:
                controls.append(
                    ft.OutlinedButton(
                        content=f"Stop {name}",
                        on_click=lambda e, name=name: self.stop_card(name),
                    )
                )
        self.orphan_row.controls = controls

    def _build_card(self, item: TaskItem, run: CardRun | None, error: str | None) -> ft.Control:
        running = run is not None
        return ft.Container(
            padding=ft.Padding.only(left=14, top=12, right=10, bottom=12),
            bgcolor=ft.Colors.SURFACE_CONTAINER_LOW,
            border_radius=12,
            border=ft.Border.all(
                1,
                ft.Colors.with_opacity(0.45, GREEN) if running else ft.Colors.OUTLINE_VARIANT,
            ),
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text(
                                item.name,
                                size=13,
                                weight=ft.FontWeight.BOLD,
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            self._status_pill(running),
                        ],
                        spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                    ft.Container(
                        expand=True,
                        bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
                        border_radius=8,
                        padding=ft.Padding.symmetric(horizontal=8, vertical=6),
                        content=ft.Column(
                            [
                                ft.Text(
                                    item.cmd_text or "(no command)",
                                    font_family=MONO,
                                    size=11.5,
                                    color=MUTED,
                                )
                            ],
                            spacing=0,
                            tight=True,
                            scroll=ft.ScrollMode.AUTO,
                        ),
                    ),
                    self._meta(item, run, error),
                    ft.Row(
                        [
                            self._run_button(item, running),
                            ft.OutlinedButton(
                                key=f"settings:{item.name}",
                                content=ft.Icon(ft.Icons.SETTINGS_OUTLINED, size=16),
                                tooltip="Settings",
                                on_click=lambda e, item=item: self.open_card_settings(item),
                            ),
                        ],
                        spacing=8,
                    ),
                ],
                spacing=8,
            ),
        )

    def _status_pill(self, running: bool) -> ft.Control:
        color = GREEN if running else ft.Colors.with_opacity(0.75, MUTED)
        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=7, vertical=2),
            border_radius=20,
            bgcolor=ft.Colors.with_opacity(0.12, color),
            content=ft.Row(
                [
                    ft.Container(width=6, height=6, border_radius=3, bgcolor=color),
                    ft.Text(
                        "running" if running else "stopped",
                        size=10.5,
                        color=color,
                        weight=ft.FontWeight.BOLD,
                    ),
                ],
                spacing=5,
                tight=True,
            ),
        )

    def _run_button(self, item: TaskItem, running: bool) -> ft.Control:
        if running:
            return ft.FilledButton(
                key=f"run:{item.name}",
                content="Stop",
                icon=ft.Icons.STOP_ROUNDED,
                expand=True,
                style=ft.ButtonStyle(
                    bgcolor=ft.Colors.ERROR, color=ft.Colors.ON_ERROR
                ),
                on_click=lambda e, item=item: self.stop_card(item.name),
            )
        return ft.FilledButton(
            key=f"run:{item.name}",
            content="Run",
            icon=ft.Icons.PLAY_ARROW_ROUNDED,
            expand=True,
            style=ft.ButtonStyle(
                bgcolor=ft.Colors.SECONDARY_CONTAINER,
                color=ft.Colors.ON_SECONDARY_CONTAINER,
            ),
            on_click=lambda e, item=item: self.run_card(item),
        )

    def _meta(self, item: TaskItem, run: CardRun | None, error: str | None) -> ft.Control:
        if error is not None:
            return ft.Row(
                [
                    ft.Icon(ft.Icons.ERROR_OUTLINE, size=13, color=ft.Colors.ERROR),
                    ft.Text(
                        error,
                        size=11,
                        color=ft.Colors.ERROR,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        tooltip=error,
                        expand=True,
                    ),
                ],
                spacing=4,
            )
        if run is not None:
            text = f"since {_hhmm(run.started_at)} · pid {run.pid_text}"
        else:
            text = "—" if item.cwd is None else f"cwd {item.cwd}"
        return ft.Text(
            text, size=11, color=MUTED, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS
        )

    # --------------------------------------------------------------- actions

    def run_card(self, item: TaskItem) -> None:
        self.procs.start(item)
        self.render()

    def stop_card(self, name: str) -> None:
        self.procs.stop(name)
        self.render()

    def reload_settings(self) -> None:
        self.config.reload(force=True)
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
        self.page.show_dialog(
            CardSettingsDialog(
                page=self.page,
                item=item,
                running=self.procs.run_for(item.name) is not None,
                settings_path=str(self.paths.settings_path),
                expander=self.procs.expand,
                on_save=lambda updated, item=item: self.save_card(item, updated),
            )
        )

    def open_settings(self) -> None:
        self.page.show_dialog(AppSettingsDialog(self.page, self.settings, self.paths))


def main(page: ft.Page) -> None:
    app = MpmApp(page, AppPaths.resolve())
    app.boot()
    page.run_task(app.ticker)

