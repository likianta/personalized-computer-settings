"""Desktop launcher entry for MyPC Task Manager."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_PORT = 2001


def _debug_binary() -> str:
    explicit = os.environ.get('MARIOFLET_DEBUG_BINARY', '').strip()
    if explicit:
        return explicit
    candidate = ROOT.parent.joinpath('marioflet', 'bin', 'current')
    if candidate.joinpath('marioflet_debug.exe').is_file():
        return str(candidate)
    return ''


def main() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, 'w', encoding='utf-8')
    if sys.stderr is None:
        sys.stderr = open(os.devnull, 'w', encoding='utf-8')

    os.chdir(ROOT)
    from marioflet.__main__ import dev

    port_text = os.environ.get('MARIOFLET_DEV_PORT', '').strip()
    port = int(port_text) if port_text else DEFAULT_PORT
    dev(
        script='mypc_task_manager/mpm_flet.py',
        port=port,
        ignore_dirs='data',
        client_binary_path=_debug_binary(),
        window_size='1040x1000',
        min_window_size='720x480',
    )


if __name__ == '__main__':
    main()
