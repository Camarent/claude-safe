#!/usr/bin/env python3
"""Backlog entries of the auto-fixer agent (its fix reports are written by cs_report.py).

fix_report.py backlog --cause C --sentence S --done D --report R --status T [--backlog PATH] -> file one open problem (nothing when fixed or repeated)
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pipeline.backlog_file import BacklogStore, backlog_store
from pipeline.configuration import FIX_CAUSES, FIX_STATUSES
from pipeline.fixer_report import add_backlog_line


def _store(backlog: str | None) -> BacklogStore:
    """The backlog file: the one --backlog names, else the notes file of the main checkout. The origin is the checkout folder name, plus the batch of the env var."""
    return backlog_store(Path.cwd(), os.environ, path=backlog)


def _cmd_backlog(args: argparse.Namespace) -> int:
    try:
        outcome = add_backlog_line(_store(args.backlog), args.cause, args.sentence, args.done, args.report, args.status)
    except ValueError as err:
        print(err, file=sys.stderr)
        return 1
    print(outcome)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fix_report.py", description="Backlog entries of the auto-fixer.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    backlog = sub.add_parser("backlog", help="file or extend the backlog entry of one cause")
    backlog.add_argument("--cause", required=True, choices=FIX_CAUSES)
    backlog.add_argument("--sentence", required=True, help="one sentence of the cause")
    backlog.add_argument("--done", required=True, help="one checkable sentence of the open work")
    backlog.add_argument("--report", required=True, help="path of the fix report")
    backlog.add_argument("--status", required=True, choices=FIX_STATUSES, help="the status line of the fix report; fixed files nothing")
    backlog.add_argument("--backlog", help="the backlog notes file; default the notes file of the main checkout")
    args = parser.parse_args(argv)
    return _cmd_backlog(args)


if __name__ == "__main__":
    sys.exit(main())
