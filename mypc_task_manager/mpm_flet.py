"""MyPC Task Manager, Flet edition.

Run it with marioflet (see README notes in the report):

    marioflet dev -b <marioflet>/bin/<version> --watch script mypc_task_manager/mpm_flet.py
"""

import flet as ft

from mpm_flet_app import main

ft.run(main)
