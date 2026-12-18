"""MyPC Task Manager, Flet edition.

Run it with marioflet (see the README section "Marioflet / Flet version"):

    uv run python -m marioflet dev -p 8551 --ignore-dirs ..\\data \\
        -b <marioflet>/bin/current mypc_task_manager/mpm_flet.py
"""

import flet as ft

from mpm_flet_app import main

ft.run(main)
