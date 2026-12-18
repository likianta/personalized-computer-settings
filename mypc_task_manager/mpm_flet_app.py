"""MyPC Task Manager - Flet implementation (port of main.dart)."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime

import marioflet as mf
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
    mono_fallbacks=["Paper Mono", "Consolas"],
)

MUTED = mf.LIGHT_COLORS.muted_foreground
SUCCESS = mf.LIGHT_COLORS.success
ERROR = mf.LIGHT_COLORS.destructive
PRIMARY = mf.LIGHT_COLORS.primary
CARD_MAX_WIDTH = 430
CARD_HEIGHT = 180
POLL_INTERVAL = 0.7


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

        # Header
        self.count_text = mf.Text("", size=mf.FONT_SIZE_XS, color=MUTED)
        self.running_pill_text = mf.Text(
            "", size=mf.FONT_SIZE_XS2, color=SUCCESS, weight=mf.FontWeight.BOLD
        )
        self.running_pill = mf.Badge(
            visible=False,
            content=self.running_pill_text,
            bgcolor=mf.Colors.with_opacity(0.14, SUCCESS),
            color=SUCCESS,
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
        self.grid = mf.GridView(
            expand=True,
            max_extent=CARD_MAX_WIDTH,
            child_aspect_ratio=CARD_MAX_WIDTH / CARD_HEIGHT,
            spacing=mf.SPACE_3,
            run_spacing=mf.SPACE_3,
            padding=mf.Padding.only(
                left=mf.SPACE_4,
                top=mf.SPACE_3,
                right=mf.SPACE_4,
                bottom=mf.SPACE_3,
            ),
        )
        # Orphan bar + footer
        self.orphan_row = mf.Row(spacing=mf.SPACE_2, wrap=True)
        self.orphan_bar = mf.Container(
            visible=False,
            bgcolor=mf.Colors.TERTIARY_CONTAINER,
            padding=mf.Padding.symmetric(
                horizontal=mf.SPACE_4, vertical=mf.SPACE_2
            ),
            content=mf.Row(
                [
                    mf.Icon(
                        mf.LucideIcons.TRIANGLE_ALERT,
                        size=mf.ICON_SIZE_SM,
                        color=mf.Colors.ON_TERTIARY_CONTAINER,
                    ),
                    self.orphan_row,
                ],
                spacing=mf.SPACE_2,
            ),
        )
        self.footer_state = mf.Text(
            "", size=mf.FONT_SIZE_XS, color=MUTED, max_lines=1
        )

    # ------------------------------------------------------------------- boot

    def boot(self) -> None:
        self.page.title = "MyPC Task Manager"
        self.page.theme = mf.PageTheme(
            color_scheme_seed=PRIMARY,
            font_family=mf.ui_font() or None,
            use_material3=True,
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
            mf.ShadcnTheme(
                expand=True,
                content=mf.Column(
                    [
                        self._build_header(),
                        mf.Separator(thickness=mf.BORDER_WIDTH, margin=0),
                        self.banner,
                        self.grid,
                        self.empty_box,
                        self.orphan_bar,
                        mf.Separator(thickness=mf.BORDER_WIDTH, margin=0),
                        self._build_footer(),
                    ],
                    spacing=0,
                    expand=True,
                ),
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

    def _build_header(self) -> mf.Control:
        return mf.Container(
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
                        color=PRIMARY,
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
                        key="header:reload",
                        content="Reload",
                        leading=mf.LucideIcons.REFRESH_CW,
                        variant=mf.ButtonVariant.GHOST,
                        size=mf.ButtonSize.SM,
                        on_click=lambda e: self.reload_settings(),
                    ),
                    mf.Button(
                        key="header:open-config",
                        content="Open data",
                        leading=mf.LucideIcons.FOLDER_OPEN,
                        variant=mf.ButtonVariant.GHOST,
                        size=mf.ButtonSize.SM,
                        on_click=lambda e: self.open_data_file(),
                    ),
                    mf.IconButton(
                        key="header:settings",
                        icon=mf.LucideIcons.SETTINGS,
                        variant=mf.ButtonVariant.GHOST,
                        icon_size=mf.ICON_SIZE_SM,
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
        self.grid.controls = [
            self._build_card(
                item,
                self.procs.run_for(item.name),
                self.procs.error_for(item.name),
            )
            for item in items
        ]
        self._render_orphans(items)

        synced = self.config.synced_at
        if self.procs.last_error:
            self.footer_state.value = self.procs.last_error
            self.footer_state.color = ERROR
        elif synced is not None:
            self.footer_state.value = f"auto-synced {_hhmmss(synced)}"
            self.footer_state.color = MUTED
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
                    color=mf.Colors.ON_TERTIARY_CONTAINER,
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

    def _build_card(
        self, item: TaskItem, run: CardRun | None, error: str | None
    ) -> mf.Control:
        running = run is not None
        return mf.Card(
            padding=mf.Padding.all(mf.SPACE_3),
            content=mf.Column(
                [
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
                    ),
                    self._meta(run, error),
                    mf.Container(expand=True),
                    mf.Row(
                        [
                            self._run_button(item, running),
                            mf.IconButton(
                                key=f"settings:{item.name}",
                                icon=mf.LucideIcons.SETTINGS,
                                variant=mf.ButtonVariant.OUTLINE,
                                icon_size=mf.ICON_SIZE_SM,
                                on_click=lambda e, item=item: (
                                    self.open_card_settings(item)
                                ),
                            ),
                        ],
                        spacing=mf.SPACE_2,
                    ),
                ],
                spacing=mf.SPACE_2,
            ),
        )

    def _status_pill(self, running: bool) -> mf.Control:
        # Opaque label on a light tint: the old 75%-opacity grey on a 12% tint
        # of itself was too close to its own background to read comfortably.
        color = SUCCESS if running else MUTED
        return mf.Badge(
            content=mf.Row(
                [
                    mf.Container(
                        width=6, height=6, border_radius=3, bgcolor=color
                    ),
                    mf.Text(
                        "running" if running else "stopped",
                        size=mf.FONT_SIZE_XS2,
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

    def _meta(self, run: CardRun | None, error: str | None) -> mf.Control:
        if error is not None:
            return mf.Row(
                [
                    mf.Icon(
                        mf.LucideIcons.CIRCLE_ALERT,
                        size=mf.ICON_SIZE_SM,
                        color=ERROR,
                    ),
                    mf.Text(
                        error,
                        size=mf.FONT_SIZE_XS,
                        color=ERROR,
                        max_lines=1,
                        overflow=mf.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                ],
                spacing=mf.SPACE_1,
            )
        if run is not None:
            text = f"since {_hhmm(run.started_at)} · pid {run.pid_text}"
        else:
            # The command and its working directory live in Card Settings only.
            text = "—"
        return mf.Text(
            text,
            size=mf.FONT_SIZE_XS,
            color=MUTED,
            max_lines=1,
            overflow=mf.TextOverflow.ELLIPSIS,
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
        self.page.show_dialog(
            AppSettingsDialog(self.page, self.settings, self.paths)
        )


def main(page: mf.Page) -> None:
    app = MpmApp(page, AppPaths.resolve())
    app.boot()
    page.run_task(app.ticker)
