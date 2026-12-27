#!/usr/bin/env python3
"""Fix report tool for the auto-fixer agent.

fix_report.py backlog --cause C --sentence S --done D --report R --status T [--backlog PATH] -> file one open problem (nothing when fixed or repeated)
fix_report.py check PATH                                                       -> JSON of a fix report header; exit 1 when invalid
"""

import argparse
import dataclasses
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pipeline.backlog_file import BacklogStore, backlog_store
from pipeline.configuration import FIX_CAUSES, FIX_STATUSES
from pipeline.fixer_report import add_backlog_line, parse_header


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


def _cmd_check(args: argparse.Namespace) -> int:
    try:
        text = Path(args.path).read_text(encoding="utf-8")
    except OSError as err:
        print(f"cannot read {args.path}: {err.strerror}", file=sys.stderr)
        return 1
    except UnicodeDecodeError as err:
        print(f"not UTF-8 text: {args.path}: {err.reason}", file=sys.stderr)
        return 1
    header = parse_header(text)
    if header is None:
        print(f"invalid fix report header: {args.path}", file=sys.stderr)
        return 1
    print(json.dumps(dataclasses.asdict(header), sort_keys=True))
    return 0


_COMMANDS = {"backlog": _cmd_backlog, "check": _cmd_check}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fix_report.py", description="Fix reports and backlog entries of the auto-fixer.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    backlog = sub.add_parser("backlog", help="file or extend the backlog entry of one cause")
    backlog.add_argument("--cause", required=True, choices=FIX_CAUSES)
    backlog.add_argument("--sentence", required=True, help="one sentence of the cause")
    backlog.add_argument("--done", required=True, help="one checkable sentence of the open work")
    backlog.add_argument("--report", required=True, help="path of the fix report")
    backlog.add_argument("--status", required=True, choices=FIX_STATUSES, help="the status line of the fix report; fixed files nothing")
    backlog.add_argument("--backlog", help="the backlog notes file; default the notes file of the main checkout")
    check = sub.add_parser("check", help="validate a fix report header")
    check.add_argument("path")
    args = parser.parse_args(argv)
    return _COMMANDS[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
