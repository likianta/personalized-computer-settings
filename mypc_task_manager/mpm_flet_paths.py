"""Where MPM keeps config.yaml and its runtime files (Flet port of mpm_paths.dart)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

HOME_DIR_NAME = "mypc_task_manager"


@dataclass
class AppPaths:
    home: Path

    @classmethod
    def resolve(cls) -> AppPaths:
        here = Path(__file__).resolve().parent
        if (here / "config.yaml").is_file():
            return cls(here)
        # Same upward walk as the Flutter version: works when the sources are
        # started from the repository root instead of this folder.
        for parent in [here, *here.parents][:10]:
            nested = parent / HOME_DIR_NAME
            if (nested / "config.yaml").is_file():
                return cls(nested)
            if (parent / "config.yaml").is_file():
                return cls(parent)
        return cls(here)

    @property
    def config_path(self) -> Path:
        """The Flutter edition's card list; only read to seed the JSON file."""
        return self.home / "config.yaml"

    @property
    def data_dir(self) -> Path:
        """Everything this edition writes at runtime lives here.

        It sits at the repository root, next to `mypc_task_manager/`, so that
        the watcher around the app script never sees these files change.
        """
        return self.home.parent / "data"

    @property
    def settings_path(self) -> Path:
        return self.data_dir / "mypc_task_settings.json"

    @property
    def state_path(self) -> Path:
        return self.data_dir / "state.json"

    @property
    def app_settings_path(self) -> Path:
        return self.home / "app_settings.json"

    @property
    def log_path(self) -> Path:
        return self.data_dir / "runtime.log"

    def ensure_data_dir(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)


@dataclass
class AppSettings:
    """App level preferences (currently the bore relay credentials)."""

    paths: AppPaths
    bore_secret: str = ""
    bore_ip: str = "47.102.108.149"
    secret_source: str = "unset"

    def load(self) -> None:
        env_secret = (os.environ.get("BORE_SECRET") or "").strip()
        if env_secret:
            self.bore_secret = env_secret
            self.secret_source = "env:BORE_SECRET"
        try:
            raw = self.paths.app_settings_path.read_text(encoding="utf-8")
            decoded = json.loads(raw)
        except (OSError, ValueError):
            return
        if not isinstance(decoded, dict):
            return
        secret = decoded.get("boreSecret")
        if isinstance(secret, str) and secret.strip():
            self.bore_secret = secret
            self.secret_source = "app_settings.json"
        ip = decoded.get("boreIp")
        if isinstance(ip, str) and ip.strip():
            self.bore_ip = ip

    def update(self, secret: str, ip: str) -> None:
        self.bore_secret = secret.strip()
        self.bore_ip = ip.strip() or "47.102.108.149"
        self.secret_source = "app_settings.json" if self.bore_secret else "unset"
        self.paths.app_settings_path.write_text(
            json.dumps(
                {"boreSecret": self.bore_secret, "boreIp": self.bore_ip},
                indent=2,
            ),
            encoding="utf-8",
        )
