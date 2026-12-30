"""Forwarder to cs_backlog_loop.py: a timer unit installed before the rename runs this path.

`cs-backlog-loop install` writes the new path; delete this file when no installed unit names it."""

import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("cs_backlog_loop.py")), run_name="__main__")
