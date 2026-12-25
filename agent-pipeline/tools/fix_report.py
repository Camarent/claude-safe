#!/usr/bin/env python3
"""Fix report tool for the auto-fixer agent.

fix_report.py later --cause C --sentence S --done D --report R [--later PATH]  -> file or extend the later entry of the cause
fix_report.py check PATH                                                       -> JSON of a fix report header; exit 1 when invalid
"""

import argparse
import dataclasses
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pipeline.configuration import ENV_LATER_BATCH, FIX_CAUSES, LATER_NOTES_PATH
from pipeline.fixer_report import add_later_line, parse_header
from pipeline.later_file import LaterStore, main_checkout


def _store(later: str | None) -> LaterStore:
    """The later file: the one --later names, else the notes file of the main checkout. The origin is the checkout folder name, plus the batch of the env var."""
    main = main_checkout(Path.cwd())
    return LaterStore(later or main / LATER_NOTES_PATH, main.name, batch=os.environ.get(ENV_LATER_BATCH) or None)


def _cmd_later(args: argparse.Namespace) -> int:
    try:
        added = add_later_line(_store(args.later), args.cause, args.sentence, args.done, args.report)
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
    parser = argparse.ArgumentParser(prog="fix_report.py", description="Fix reports and later entries of the auto-fixer.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    later = sub.add_parser("later", help="file or extend the later entry of one cause")
    later.add_argument("--cause", required=True, choices=FIX_CAUSES)
    later.add_argument("--sentence", required=True, help="one sentence of the cause")
    later.add_argument("--done", required=True, help="one checkable sentence of the open work")
    later.add_argument("--report", required=True, help="path of the fix report")
    later.add_argument("--later", help="the later notes file; default the notes file of the main checkout")
    check = sub.add_parser("check", help="validate a fix report header")
    check.add_argument("path")
    args = parser.parse_args(argv)
    return _COMMANDS[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
