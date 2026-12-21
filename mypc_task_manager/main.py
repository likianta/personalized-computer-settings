"""MyPC Task Manager, marioflet edition.

Run it with marioflet (see the README):

    uv run python -m marioflet dev -p 8551 --ignore-dirs ..\\data \\
        -b <marioflet>/bin/current mypc_task_manager/main.py
"""

import marioflet as mf
from app import main

mf.configure_window(
    width=1040,
    height=1000,
    min_width=720,
    min_height=480,
    center=True,
)
mf.run(main)
