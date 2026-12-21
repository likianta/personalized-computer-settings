"""Card settings / app settings dialogs (port of mpm_dialogs.dart)."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Callable

import marioflet as mf
from mpm_flet_config import ARG_KEY_PATTERN
from mpm_flet_config import ArgKind
from mpm_flet_config import CardArg
from mpm_flet_config import TaskItem
from mpm_flet_paths import AppPaths
from mpm_flet_paths import AppSettings

def _themed(control: mf.Control) -> mf.ShadcnTheme:
    """Dialogs render outside the main ShadcnTheme subtree, so re-apply it."""
    return mf.ShadcnTheme(content=control)


_FOLDER_SCRIPT = r"""
Add-Type -AssemblyName System.Windows.Forms
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.Description = 'Select a folder'
if ($env:MPM_INITIAL_PATH) { $dialog.SelectedPath = $env:MPM_INITIAL_PATH }
if ($dialog.ShowDialog() -eq 'OK') { [Console]::Out.Write($dialog.SelectedPath) }
"""


def _pick_folder(initial: str) -> str:
    env = dict(os.environ)
    env["MPM_INITIAL_PATH"] = initial
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", _FOLDER_SCRIPT],
            capture_output=True,
            env=env,
            check=False,
        )
    except OSError:
        return ""
    return (result.stdout or b"").decode("utf-8", errors="replace").strip()


def _to_store_path(path: str) -> str:
    """Rewrites `C:\\Likianta\\...` to the `$likianta/...` store form."""
    out = path.replace("\\", "/")
    lower = out.lower()
    if lower == "c:/likianta" or lower.startswith("c:/likianta/"):
        return "$likianta" + out[len("c:/likianta") :]
    return out


def _to_physical_path(expr: str) -> str:
    """Best effort expansion; only used to seed the folder picker."""
    out = re.sub(r"\$likianta\b", "C:/Likianta", expr, flags=re.IGNORECASE)
    return re.sub(r"\$\w+", "", out).strip()


@dataclass
class _ArgRow:
    kind: ArgKind
    key: str = ""
    text: str = ""
    toggle: bool = False

    @classmethod
    def from_arg(cls, arg: CardArg) -> _ArgRow:
        return cls(
            kind=arg.kind,
            key=arg.key,
            text=arg.text,
            toggle=arg.value if isinstance(arg.value, bool) else False,
        )

    @property
    def typed_value(self):
        if self.kind is ArgKind.TOGGLE:
            return self.toggle
        if self.kind is ArgKind.NUMBER:
            stripped = self.text.strip()
            if stripped.lstrip("-").isdigit():
                return int(stripped)
            return self.text
        return self.text


class CardSettingsDialog(mf.Sheet):
    """Edits name / args / commands / cwd and writes them to the settings file.

    The `args` map is the schema of this form: every entry becomes one field,
    and its value type decides the widget (text, number, switch or path).
    """

    def __init__(
        self,
        page: mf.Page,
        item: TaskItem,
        running: bool,
        settings_path: str,
        expander: Callable[[str, dict[str, str]], str],
        on_save: Callable[[TaskItem], TaskItem],
        dark: bool = False,
    ) -> None:
        self.host_page = page
        self.c = mf.DARK_COLORS if dark else mf.LIGHT_COLORS
        self.item = item
        self._expander = expander
        self._on_save = on_save
        self._rows = [_ArgRow.from_arg(arg) for arg in item.args]

        self.name_field = mf.Input(
            key="card-settings:name",
            value=item.name,
            label="Name",
            on_change=lambda e: self.refresh_preview(),
        )
        self.cmd_field = mf.Textarea(
            key="card-settings:commands",
            value=item.cmd_text,
            mono=True,
            label="Commands",
            description=(
                "One command per line, run in order. Supports $args and "
                "implicit variables like $strun $bore $python ..."
            ),
            min_height=90,
            max_height=220,
            on_change=lambda e: self.refresh_preview(),
        )
        self.cwd_field = mf.Input(
            key="card-settings:cwd",
            value=item.cwd or "",
            label="Working directory",
            placeholder="e.g. $likianta/temp/2026-12",
            on_change=lambda e: self.refresh_preview(),
        )
        self.preview = mf.MonoText(
            "", size=mf.FONT_SIZE_XS, selectable=True, color=self.c.muted_foreground
        )
        self.preview_box = mf.SquircleContainer(
            padding=mf.SPACE_2,
            border_radius=mf.RADIUS,
            bgcolor=self.c.secondary,
            content=mf.Column(
                [
                    mf.Text(
                        "Resolved preview",
                        size=mf.FONT_SIZE_XS2,
                        color=self.c.muted_foreground,
                    ),
                    self.preview,
                ],
                spacing=mf.SPACE_1,
                tight=True,
            ),
        )
        self.error_alert = mf.Alert(
            visible=False,
            variant=mf.AlertVariant.DESTRUCTIVE,
            icon=mf.LucideIcons.CIRCLE_ALERT,
            title="Cannot save",
            description="",
        )
        self.args_column = mf.Column(spacing=mf.SPACE_2, tight=True)

        body: list[mf.Control] = [self.error_alert]
        if running:
            body.append(
                mf.Alert(
                    icon=mf.LucideIcons.INFO,
                    title="Card is running",
                    description=(
                        "The change is written to the settings file right "
                        "away, but you need to Stop and Run again for it to "
                        "take effect."
                    ),
                )
            )
        body.extend(
            [
                self.name_field,
                mf.Row(
                    [
                        mf.Text("Arguments", weight=mf.FontWeight.BOLD),
                        mf.Text(
                            "referenced in commands as $name",
                            size=mf.FONT_SIZE_XS,
                            color=self.c.muted_foreground,
                        ),
                        mf.Container(expand=True),
                        mf.Button(
                            key="card-settings:arg-add",
                            content="Add",
                            leading=mf.LucideIcons.PLUS,
                            variant=mf.ButtonVariant.GHOST,
                            size=mf.ButtonSize.SM,
                            on_click=lambda e: self.add_row(),
                        ),
                    ],
                    spacing=mf.SPACE_2,
                ),
                self.args_column,
                self.cmd_field,
                self.cwd_field,
                self.preview_box,
            ]
        )

        super().__init__(
            modal=False,
            side=mf.SheetSide.RIGHT,
            scrollable=False,
            title="Card settings",
            description=mf.Container(
                width=540,
                content=mf.Text(
                    f"Writes back to {settings_path}",
                    max_lines=1,
                    overflow=mf.TextOverflow.ELLIPSIS,
                ),
            ),
            content=_themed(
                mf.Container(
                    width=540,
                    content=mf.Column(
                        body,
                        spacing=mf.SPACE_3,
                        tight=True,
                        horizontal_alignment=mf.CrossAxisAlignment.STRETCH,
                        scroll=mf.ScrollMode.ALWAYS,
                    ),
                )
            ),
            actions=[
                _themed(
                    mf.Button(
                        key="card-settings:cancel",
                        content="Cancel",
                        variant=mf.ButtonVariant.OUTLINE,
                        width=120,
                        on_click=lambda e: self.host_page.pop_dialog(),
                    )
                ),
                _themed(
                    mf.Button(
                        key="card-settings:save",
                        content="Save",
                        width=120,
                        on_click=lambda e: self.save(),
                    )
                ),
            ],
        )
        self.rebuild_rows()
        self.refresh_preview()

    # ------------------------------------------------------------------- rows

    def _touch(self, control: mf.Control) -> None:
        """Pushes a change, ignoring the dialog not being on screen yet."""
        try:
            control.update()
        except RuntimeError:
            pass

    def rebuild_rows(self) -> None:
        self.args_column.controls = [
            self._build_arg_row(index, row) for index, row in enumerate(self._rows)
        ]
        self._touch(self.args_column)

    def _build_arg_row(self, index: int, row: _ArgRow) -> mf.Control:
        key_field = mf.Input(
            key=f"card-settings:arg-key:{index}",
            value=row.key,
            placeholder="port",
            on_change=lambda e, row=row: self._set(row, "key", e.control.value),
        )
        return mf.Row(
            [
                mf.Container(width=150, content=key_field),
                mf.Text("=", color=self.c.muted_foreground),
                mf.Container(
                    expand=True, content=self._build_arg_value(index, row)
                ),
                mf.IconButton(
                    key=f"card-settings:arg-remove:{index}",
                    icon=mf.LucideIcons.MINUS_CIRCLE,
                    variant=mf.ButtonVariant.GHOST,
                    icon_size=mf.ICON_SIZE_SM,
                    on_click=lambda e, index=index: self.remove_row(index),
                ),
            ],
            spacing=mf.SPACE_2,
            vertical_alignment=mf.CrossAxisAlignment.CENTER,
        )

    def _build_arg_value(self, index: int, row: _ArgRow) -> mf.Control:
        if row.kind is ArgKind.TOGGLE:
            return mf.Row(
                [
                    mf.Switch(
                        key=f"card-settings:arg-toggle:{index}",
                        value=row.toggle,
                        on_change=lambda e, row=row: self._set(
                            row, "toggle", e.control.value
                        ),
                    )
                ]
            )
        field = mf.Input(
            key=f"card-settings:arg-value:{index}",
            value=row.text,
            placeholder={
                ArgKind.NUMBER: "2163",
                ArgKind.PATH: "$likianta/temp/2026-12",
            }.get(row.kind, "value"),
            keyboard_type=mf.KeyboardType.NUMBER
            if row.kind is ArgKind.NUMBER
            else mf.KeyboardType.TEXT,
            on_change=lambda e, row=row: self._set(row, "text", e.control.value),
        )
        if row.kind is not ArgKind.PATH:
            return field
        return mf.Row(
            [
                mf.Container(expand=True, content=field),
                mf.IconButton(
                    key=f"card-settings:arg-browse:{index}",
                    icon=mf.LucideIcons.FOLDER_OPEN,
                    variant=mf.ButtonVariant.GHOST,
                    icon_size=mf.ICON_SIZE_SM,
                    on_click=lambda e, index=index: self.host_page.run_task(
                        self.browse, index
                    ),
                ),
            ],
            spacing=mf.SPACE_1,
        )

    def _set(self, row: _ArgRow, attribute: str, value) -> None:
        setattr(row, attribute, value)
        self.refresh_preview()

    def add_row(self) -> None:
        self._rows.append(_ArgRow(kind=ArgKind.TEXT))
        self.rebuild_rows()
        self.refresh_preview()

    def remove_row(self, index: int) -> None:
        if 0 <= index < len(self._rows):
            del self._rows[index]
        self.rebuild_rows()
        self.refresh_preview()

    async def browse(self, index: int) -> None:
        row = self._rows[index]
        picked = await asyncio.to_thread(_pick_folder, _to_physical_path(row.text))
        if not picked:
            return
        row.text = _to_store_path(picked)
        self.rebuild_rows()
        self.refresh_preview()

    # ---------------------------------------------------------------- preview

    def _collect_args(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for row in self._rows:
            key = row.key.strip()
            if not key:
                continue
            out[key] = (
                ("true" if row.toggle else "false")
                if row.kind is ArgKind.TOGGLE
                else row.text.strip()
            )
        return out

    def refresh_preview(self) -> None:
        args = self._collect_args()
        lines: list[str] = []
        unresolved: list[str] = []
        failure: str | None = None

        def resolve(raw: str) -> None:
            nonlocal failure
            try:
                resolved = self._expander(raw, args)
            except Exception as exc:  # noqa: BLE001 - shown to the user
                if failure is None:
                    failure = str(exc)
                lines.append(raw)
                return
            lines.append(resolved)
            for name in re.findall(r"\$(\w+)", resolved):
                if name not in args and name not in unresolved:
                    unresolved.append(name)

        for line in (self.cmd_field.value or "").splitlines():
            if line.strip():
                resolve(line.strip())
        cwd = (self.cwd_field.value or "").strip()
        if cwd:
            resolve(f"cwd: {cwd}")

        text = "\n".join(lines) if lines else "(empty)"
        if unresolved:
            text += (
                "\n\nUnresolved variables (kept literally): "
                + ", ".join(f"${name}" for name in unresolved)
            )
        if failure:
            text += f"\n\n{failure}"
        self.preview.value = text
        self._touch(self.preview)

    # ------------------------------------------------------------------- save

    def show_error(self, message: str) -> None:
        self.error_alert.description = message
        self.error_alert.visible = True
        self._touch(self.error_alert)

    def save(self) -> None:
        name = (self.name_field.value or "").strip()
        cmds = [
            line.strip()
            for line in (self.cmd_field.value or "").splitlines()
            if line.strip()
        ]
        if not name:
            self.show_error("Card name must not be empty.")
            return
        if not cmds:
            self.show_error("At least one command is required.")
            return

        args: list[CardArg] = []
        for row in self._rows:
            key = row.key.strip()
            if not key:
                continue
            if not ARG_KEY_PATTERN.match(key):
                self.show_error(
                    f'Argument name "{key}" may only contain letters, digits '
                    "and underscores."
                )
                return
            if (
                row.kind is ArgKind.NUMBER
                and not row.text.strip().lstrip("-").isdigit()
            ):
                self.show_error(f'Argument "{key}" must be a whole number.')
                return
            args.append(CardArg(key=key, value=row.typed_value))
        keys = [arg.key for arg in args]
        if len(keys) != len(set(keys)):
            self.show_error("Duplicate argument name.")
            return

        cwd = (self.cwd_field.value or "").strip()
        try:
            self._on_save(
                TaskItem(name=name, cmds=cmds, args=args, cwd=cwd or None)
            )
        except Exception as exc:  # noqa: BLE001 - shown to the user
            self.show_error(str(exc))
            return
        self.host_page.pop_dialog()


class AppSettingsDialog(mf.Dialog):
    """Global preferences that do not belong to a single card."""

    def __init__(
        self,
        page: mf.Page,
        settings: AppSettings,
        paths: AppPaths,
        dark: bool = False,
    ) -> None:
        self.host_page = page
        self.c = mf.DARK_COLORS if dark else mf.LIGHT_COLORS
        self._settings = settings
        self._secret = mf.Input(
            key="app-settings:secret",
            value=settings.bore_secret,
            label="bore secret (for $bore)",
            description="Leave empty to use the BORE_SECRET env variable",
        )
        self._ip = mf.Input(
            key="app-settings:ip",
            value=settings.bore_ip,
            label="bore relay host",
        )

        def path_line(label: str, path) -> mf.Row:
            # The paths are longer than the dialog: let them shrink and
            # ellipsize, otherwise the row overflows on the right.
            value = str(path)
            return mf.Row(
                [
                    mf.Container(
                        width=110,
                        content=mf.Text(
                            label, size=mf.FONT_SIZE_XS, color=self.c.muted_foreground
                        ),
                    ),
                    mf.MonoText(
                        value,
                        size=mf.FONT_SIZE_XS,
                        selectable=True,
                        max_lines=1,
                        overflow=mf.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                ],
                spacing=mf.SPACE_2,
            )

        super().__init__(
            modal=False,
            title="Settings",
            content=_themed(
                mf.Container(
                    width=620,
                    content=mf.Column(
                        [
                            self._secret,
                            self._ip,
                            mf.Separator(thickness=mf.BORDER_WIDTH, margin=0),
                            mf.Text("Files", weight=mf.FontWeight.BOLD),
                            path_line("settings", paths.settings_path),
                            path_line("run state", paths.state_path),
                            path_line("log", paths.log_path),
                            path_line("these settings", paths.app_settings_path),
                        ],
                        spacing=mf.SPACE_3,
                        tight=True,
                        scroll=mf.ScrollMode.AUTO,
                    ),
                )
            ),
            actions=[
                _themed(
                    mf.Button(
                        key="app-settings:cancel",
                        content="Cancel",
                        variant=mf.ButtonVariant.OUTLINE,
                        on_click=lambda e: self.host_page.pop_dialog(),
                    )
                ),
                _themed(
                    mf.Button(
                        key="app-settings:save",
                        content="Save",
                        on_click=lambda e: self.save(),
                    )
                ),
            ],
        )

    def save(self) -> None:
        self._settings.update(
            secret=self._secret.value or "", ip=self._ip.value or ""
        )
        self.host_page.pop_dialog()
