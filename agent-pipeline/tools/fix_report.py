#!/usr/bin/env python3
"""Fix report tool for the auto-fixer agent.

fix_report.py later --cause C --sentence S --report R [--date D] [--later PATH]  -> add or extend the later.md line of the cause
fix_report.py check PATH                                                          -> JSON of a fix report header; exit 1 when invalid
"""

import argparse
import dataclasses
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pipeline.configuration import FIX_CAUSES, LATER_NOTES_PATH
from pipeline.fixer_report import add_later_line, parse_header


def _cmd_later(args: argparse.Namespace) -> int:
    date = args.date or datetime.now(UTC).date().isoformat()
    try:
        added = add_later_line(args.later, date, args.cause, args.sentence, args.report)
    except ValueError as err:
        print(err, file=sys.stderr)
        return 1
    print("added" if added else "extended")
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


_COMMANDS = {"later": _cmd_later, "check": _cmd_check}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fix_report.py", description="Fix reports and later.md lines of the auto-fixer.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    later = sub.add_parser("later", help="add or extend the later.md line of one cause")
    later.add_argument("--cause", required=True, choices=FIX_CAUSES)
    later.add_argument("--sentence", required=True, help="one sentence of the cause")
    later.add_argument("--report", required=True, help="path of the fix report")
    later.add_argument("--date", help="YYYY-MM-DD; default today in UTC")
    later.add_argument("--later", default=LATER_NOTES_PATH, help="the later notes file")
    check = sub.add_parser("check", help="validate a fix report header")
    check.add_argument("path")
    args = parser.parse_args(argv)
    return _COMMANDS[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
