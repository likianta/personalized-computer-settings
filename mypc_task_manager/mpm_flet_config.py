"""Card store for the Flet edition (JSON, no comment-preserving YAML).

The Flet app keeps its own copy of the card list in
`data/mypc_task_settings.json`. `config.yaml` stays untouched for the Flutter
edition: the JSON file is created from it the first time the app runs, and from
then on only the JSON file is read and written.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

import yaml

from mpm_flet_paths import AppPaths

ARG_KEY_PATTERN = re.compile(r"^\w+$")
JSON_VERSION = 1


class ConfigError(Exception):
    """A message that is meant to be shown to the user as-is."""


class ArgKind(str, Enum):
    """Which editor widget one argument needs.

    Derived from the JSON type of the value, so the file stays the single
    source of truth for the settings form.
    """

    TEXT = "text"
    PATH = "path"
    NUMBER = "number"
    TOGGLE = "toggle"


@dataclass
class CardArg:
    """One entry of a card's `args` map, referenced as `$key` in cmd / cwd."""

    key: str
    value: Any

    @property
    def kind(self) -> ArgKind:
        if isinstance(self.value, bool):
            return ArgKind.TOGGLE
        if isinstance(self.value, int):
            return ArgKind.NUMBER
        text = str(self.value)
        if text.startswith("$") or "/" in text or "\\" in text:
            return ArgKind.PATH
        return ArgKind.TEXT

    @property
    def text(self) -> str:
        return str(self.value)


@dataclass
class TaskItem:
    """One card."""

    name: str
    cmds: list[str] = field(default_factory=list)
    args: list[CardArg] = field(default_factory=list)
    cwd: str | None = None

    @property
    def arg_values(self) -> dict[str, str]:
        return {arg.key: arg.text for arg in self.args}

    @property
    def cmd_text(self) -> str:
        return "\n".join(self.cmds)


# ------------------------------------------------------------------ card data


def _read_cmds(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(e).strip() for e in raw if str(e).strip()]
    text = str(raw).strip()
    return [text] if text else []


def _read_args(raw: Any, index: int) -> list[CardArg]:
    if raw is None:
        return []
    if not isinstance(raw, dict):
        raise ConfigError(
            f'entry #{index + 1}: "args" must be a "key: value" map.'
        )
    args: list[CardArg] = []
    for key, value in raw.items():
        name = str(key).strip()
        if not ARG_KEY_PATTERN.match(name):
            raise ConfigError(
                f'entry #{index + 1}: argument "{name}" may only contain '
                "letters, digits and underscores."
            )
        args.append(CardArg(key=name, value=_arg_value(value)))
    return args


def _arg_value(raw: Any) -> Any:
    if raw is None:
        return ""
    if isinstance(raw, bool) or isinstance(raw, int):
        return raw
    return str(raw)


def _cards_from_mapping(raw: Any) -> list[TaskItem]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError('the card list must be a list ("- name: ...").')
    items: list[TaskItem] = []
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise ConfigError(f"entry #{i + 1} is not a map.")
        name = str(entry.get("name") or "").strip()
        items.append(
            TaskItem(
                name=name or f"Untitled card {i + 1}",
                cmds=_read_cmds(entry.get("cmd")),
                args=_read_args(entry.get("args"), i),
                cwd=None if entry.get("cwd") is None else str(entry["cwd"]),
            )
        )
    return items


def cards_from_json(text: str) -> list[TaskItem]:
    doc = json.loads(text)
    if not isinstance(doc, dict):
        raise ConfigError("the settings file must be a JSON object.")
    return _cards_from_mapping(doc.get("cards"))


def cards_from_yaml(text: str) -> list[TaskItem]:
    """Reads the Flutter edition's config.yaml (migration only)."""
    return _cards_from_mapping(yaml.safe_load(text))


def cards_to_json(items: list[TaskItem]) -> dict[str, Any]:
    cards: list[dict[str, Any]] = []
    for item in items:
        card: dict[str, Any] = {"name": item.name}
        if item.args:
            card["args"] = {arg.key: arg.value for arg in item.args}
        card["cmd"] = list(item.cmds)
        if item.cwd:
            card["cwd"] = item.cwd
        cards.append(card)
    return {"version": JSON_VERSION, "cards": cards}


def dump_json(doc: dict[str, Any]) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def write_settings(path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def read_settings(path) -> str:
    return path.read_bytes().decode("utf-8")


class ConfigStore:
    """Loads the card list, notices external edits and writes card edits back."""

    def __init__(self, paths: AppPaths) -> None:
        self.paths = paths
        self.items: list[TaskItem] = []
        self.error: str | None = None
        self.synced_at: datetime | None = None
        self._text: str | None = None

    def reload(self, force: bool = False) -> bool:
        """Re-reads the file; returns `True` when the UI should be rebuilt."""
        try:
            text = self._read_or_migrate()
        except OSError as exc:
            message = f"Cannot read {self.paths.settings_path.name}: {exc}"
            if self.error == message:
                return False
            self.error = message
            return True
        if not force and text == self._text:
            return False
        self._text = text
        try:
            self.items = cards_from_json(text)
            self.error = None
            self.synced_at = datetime.now()
        except Exception as exc:
            self.error = (
                f"Cannot parse {self.paths.settings_path.name} (still showing "
                f"the last good version): {exc}"
            )
        return True

    def _read_or_migrate(self) -> str:
        """First run: build the JSON file from config.yaml, then only use JSON."""
        settings = self.paths.settings_path
        if settings.exists():
            return read_settings(settings)
        items: list[TaskItem] = []
        if self.paths.config_path.exists():
            items = cards_from_yaml(self.paths.config_path.read_text(encoding="utf-8"))
        text = dump_json(cards_to_json(items))
        self.paths.ensure_data_dir()
        write_settings(settings, text)
        return text

    def find_by_name(self, name: str) -> TaskItem | None:
        for item in self.items:
            if item.name == name:
                return item
        return None

    def save_item(self, original_name: str, updated: TaskItem) -> TaskItem:
        """Writes [updated] into the card currently named [original_name].

        The file is re-read right before editing so that concurrent external
        edits are not silently overwritten with a stale snapshot.
        """
        text = self._read_or_migrate()
        try:
            doc = json.loads(text)
            cards = doc["cards"]
            if not isinstance(cards, list):
                raise TypeError("cards must be a list")
        except Exception as exc:
            raise ConfigError(f"Cannot edit the settings file: {exc}") from exc

        names = [str(card.get("name", "")).strip() for card in cards]
        if original_name not in names:
            raise ConfigError(
                f'Card "{original_name}" is no longer in the settings file (it '
                "may have been edited externally). Nothing was saved."
            )
        if updated.name != original_name and updated.name in names:
            raise ConfigError(f'There already is a card named "{updated.name}".')

        index = names.index(original_name)
        card = cards[index]
        # Rewrite the known keys in a stable order so an edit changes only the
        # lines it has to; unknown keys survive untouched.
        rebuilt: dict[str, Any] = {"name": updated.name}
        if updated.args:
            rebuilt["args"] = {arg.key: arg.value for arg in updated.args}
        rebuilt["cmd"] = [cmd for cmd in (c.strip() for c in updated.cmds) if cmd]
        if updated.cwd:
            rebuilt["cwd"] = updated.cwd
        # Keep keys this version does not know about; never resurrect the ones
        # the edit just removed (e.g. a cleared cwd).
        for key, value in card.items():
            if key not in rebuilt and key not in ("name", "args", "cmd", "cwd"):
                rebuilt[key] = value
        cards[index] = rebuilt

        new_text = dump_json(doc)
        self.paths.ensure_data_dir()
        write_settings(self.paths.settings_path, new_text)
        # Remember our own write so the poll does not treat it as an external
        # edit and rebuild the grid a second time.
        self._text = new_text
        self.items = cards_from_json(new_text)
        self.error = None
        self.synced_at = datetime.now()
        saved = self.find_by_name(updated.name)
        if saved is None:  # pragma: no cover - the card was just written
            raise ConfigError("The card could not be read back after saving.")
        return saved
