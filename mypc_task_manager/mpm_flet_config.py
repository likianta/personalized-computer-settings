"""config.yaml model and a comment-preserving editor (port of mpm_config.dart)."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from mpm_flet_paths import AppPaths

ARG_KEY_PATTERN = re.compile(r"^\w+$")
YAML_WIDTH = 4096


class ConfigError(Exception):
    """A message that is meant to be shown to the user as-is."""


class ArgKind(str, Enum):
    """Which editor widget one argument needs.

    Derived from the YAML type of the value in `config.yaml`, so the file stays
    the single source of truth for the settings form.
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
        if text.startswith("<") or "/" in text or "\\" in text:
            return ArgKind.PATH
        return ArgKind.TEXT

    @property
    def text(self) -> str:
        return str(self.value)


@dataclass
class TaskItem:
    """One card in `config.yaml`."""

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


def _reader() -> YAML:
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    yaml.width = YAML_WIDTH
    return yaml


def parse_task_items(text: str) -> list[TaskItem]:
    doc = _reader().load(io.StringIO(text))
    if doc is None:
        return []
    if not isinstance(doc, list):
        raise ConfigError('config.yaml must be a list of cards ("- name: ...").')
    items: list[TaskItem] = []
    for i, raw in enumerate(doc):
        if not isinstance(raw, dict):
            raise ConfigError(f"config.yaml entry #{i + 1} is not a map.")
        name = str(raw.get("name") or "").strip()
        items.append(
            TaskItem(
                name=name or f"Untitled card {i + 1}",
                cmds=_read_cmds(raw.get("cmd")),
                args=_read_args(raw.get("args"), i),
                cwd=None if raw.get("cwd") is None else str(raw["cwd"]),
            )
        )
    return items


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
            f'config.yaml entry #{index + 1}: "args" must be a "key: value" map.'
        )
    args: list[CardArg] = []
    for key, value in raw.items():
        name = str(key).strip()
        if not ARG_KEY_PATTERN.match(name):
            raise ConfigError(
                f'config.yaml entry #{index + 1}: argument "{name}" may only '
                "contain letters, digits and underscores."
            )
        args.append(CardArg(key=name, value=_arg_value(value)))
    return args


def _arg_value(raw: Any) -> Any:
    if raw is None:
        return ""
    if isinstance(raw, bool) or isinstance(raw, int):
        return raw
    return str(raw)


# --------------------------------------------------------------- text editing


def _card_span(card: CommentedMap, start: int) -> tuple[int, int]:
    """Line span `[start, end)` of one top-level card, ignoring trailing comments."""

    last = start

    def walk(node: Any) -> None:
        nonlocal last
        if isinstance(node, CommentedMap):
            for key, value in node.items():
                last = max(last, node.lc.data[key][0])
                walk(value)
        elif isinstance(node, CommentedSeq):
            for index in range(len(node)):
                last = max(last, node.lc.data[index][0])
                walk(node[index])

    walk(card)
    return start, last + 1


_COMMENT_LINE = re.compile(r"^\s*#")
_INLINE_COMMENT = re.compile(r"^(?P<body>(?:[^#\"]|\"[^\"]*\")*?\S)\s+#")


def _reindent_comment_lines(lines: list[str]) -> list[str]:
    """Anchor comment-only lines to their neighbours.

    ruamel re-emits a comment at its original absolute column; because the card
    block is shifted by two spaces here, that column would drift on every save.
    """
    out = list(lines)
    for i, line in enumerate(out):
        if not _COMMENT_LINE.match(line):
            continue
        target = None
        for candidate in out[i + 1 :]:
            if candidate.strip():
                target = len(candidate) - len(candidate.lstrip())
                break
        if target is None:
            for candidate in reversed(out[:i]):
                if candidate.strip():
                    target = len(candidate) - len(candidate.lstrip())
                    break
        if target is not None:
            out[i] = " " * target + line.strip()
    return out


def _normalize_inline_comments(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        match = _INLINE_COMMENT.match(line)
        if match:
            out.append("{}  #{}".format(match.group("body"), line[match.end() :]))
        else:
            out.append(line)
    return out


def _render_card(card: CommentedMap) -> list[str]:
    """Dump one card back to the block-list style used by config.yaml.

    Dumping the whole document would re-indent every card; dumping this card on
    its own and shifting it by two spaces keeps the rest of the file untouched.
    """
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    yaml.width = YAML_WIDTH
    yaml.indent(mapping=2, sequence=2, offset=2)
    buffer = io.StringIO()
    yaml.dump(card, buffer)
    lines = buffer.getvalue().splitlines()
    if not lines:
        return []
    head = re.match(r"^name:\s*(.*)$", lines[0])
    if head:
        out = [f"- name: {head.group(1)}"]
    else:  # a card without a name: the first key opens the block
        out = ["- " + lines[0].strip()]
    out.extend("  " + line if line.strip() else "" for line in lines[1:])
    # Comments below the card belong to the parent sequence; the original ones
    # are left in place, so do not emit them here.
    while out and (not out[-1].strip() or _COMMENT_LINE.match(out[-1])):
        out.pop()
    return _normalize_inline_comments(_reindent_comment_lines(out))


def read_config_text(path: Path) -> str:
    """Reads the file without any newline translation."""
    return path.read_bytes().decode("utf-8")


def write_config_text(path: Path, text: str) -> None:
    """Writes the text back byte for byte - no newline translation either."""
    with open(path, "w", encoding="utf-8", newline="") as stream:
        stream.write(text)


def _write_card_text(text: str, index: int, card: CommentedMap) -> str:
    data = _reader().load(io.StringIO(text))
    start = data.lc.data[index][0]
    _, end = _card_span(data[index], start)
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    merged = lines[:start] + _render_card(card) + lines[end:]
    return newline.join(merged) + (newline if text.endswith("\n") else "")


def _set_cmds(card: CommentedMap, cmds: list[str]) -> None:
    """Writes `cmd` without flattening the YAML shape.

    A card that used a block list keeps one, and the commands are rewritten one
    by one so that comments written next to them survive.
    """
    node = card.get("cmd")
    if isinstance(node, CommentedSeq):
        shared = min(len(node), len(cmds))
        for i in range(shared):
            node[i] = cmds[i]
        if len(cmds) > shared:
            node.extend(cmds[shared:])
        elif len(cmds) < shared:
            del node[shared:]
        return
    card["cmd"] = cmds[0] if len(cmds) == 1 else cmds


def _set_args(
    card: CommentedMap,
    previous: list[CardArg],
    updated: list[CardArg],
) -> None:
    wanted = {arg.key: arg.value for arg in updated}
    if not wanted:
        card.pop("args", None)
        return
    if not isinstance(card.get("args"), dict):
        card["args"] = dict(wanted)
        return
    for arg in previous:
        if arg.key not in wanted:
            del card["args"][arg.key]
    for key, value in wanted.items():
        card["args"][key] = value


class ConfigStore:
    """Loads `config.yaml`, notices external edits and writes card edits back."""

    def __init__(self, paths: AppPaths) -> None:
        self.paths = paths
        self.items: list[TaskItem] = []
        self.error: str | None = None
        self.synced_at: datetime | None = None
        self._text: str | None = None

    def reload(self, force: bool = False) -> bool:
        """Re-reads the file; returns `True` when the UI should be rebuilt."""
        try:
            text = read_config_text(self.paths.config_path)
        except OSError as exc:
            message = f"Cannot read config.yaml: {exc}"
            if self.error == message:
                return False
            self.error = message
            return True
        if not force and text == self._text:
            return False
        self._text = text
        try:
            self.items = parse_task_items(text)
            self.error = None
            self.synced_at = datetime.now()
        except Exception as exc:
            self.error = (
                "Cannot parse config.yaml (still showing the last good "
                f"version): {exc}"
            )
        return True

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
        text = read_config_text(self.paths.config_path)
        current = parse_task_items(text)
        index = next((i for i, item in enumerate(current) if item.name == original_name), -1)
        if index < 0:
            raise ConfigError(
                f'Card "{original_name}" is no longer in config.yaml (it may have '
                "been edited externally). Nothing was saved."
            )
        if updated.name != original_name and any(
            item.name == updated.name for item in current
        ):
            raise ConfigError(
                f'There already is a card named "{updated.name}".'
            )

        doc = _reader().load(io.StringIO(text))
        card = doc[index]
        card["name"] = updated.name
        cmds = [cmd.strip() for cmd in updated.cmds if cmd.strip()]
        _set_cmds(card, cmds)
        _set_args(card, current[index].args, updated.args)
        cwd = (updated.cwd or "").strip()
        if cwd:
            card["cwd"] = cwd
        else:
            card.pop("cwd", None)

        new_text = _write_card_text(text, index, card)
        write_config_text(self.paths.config_path, new_text)
        # Remember our own write so the poll does not treat it as an external
        # edit and rebuild the grid a second time.
        self._text = new_text
        self.items = parse_task_items(new_text)
        self.error = None
        self.synced_at = datetime.now()
        if len(self.items) > index and self.items[index].name == updated.name:
            return self.items[index]
        return next(item for item in self.items if item.name == updated.name)
