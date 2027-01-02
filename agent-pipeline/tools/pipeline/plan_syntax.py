"""Usage lines of the plan.py subcommands the architect briefs print, read from the argparse parser of cli_plan.build.

Takes the parser as an argument: importing cli_plan here would close a cycle, since cli_plan imports plan_run and plan_run uses this module."""

import argparse

from .configuration import tool_cmd

SUBCOMMANDS = (
    "plan-init",
    "phase",
    "stage-init",
    "task",
    "batch",
    "manual-step",
    "edit-task",
    "drop-task",
    "amend",
    "acceptance",
    "check",
    "rules",
)  # the subcommands whose syntax the briefs print
PLAN = tool_cmd("plan.py")


def usage_text(parser: argparse.ArgumentParser) -> str:
    """-> one line per SUBCOMMANDS entry: `plan.py <name>` and each option of its subparser; a required option is bare, an optional one is in brackets."""
    subparsers = next(act for act in parser._actions if isinstance(act, argparse._SubParsersAction)).choices
    return "".join(f"{_line(name, subparsers[name])}\n" for name in SUBCOMMANDS)


def _line(name: str, sub: argparse.ArgumentParser) -> str:
    parts = [PLAN, name]
    for act in sub._actions:
        if isinstance(act, argparse._HelpAction) or act.help == argparse.SUPPRESS:  # a hidden option is not offered to the architect
            continue
        if not act.option_strings:  # positional: its name only
            parts.append(act.metavar or act.dest)
            continue
        opt = act.option_strings[0]
        piece = opt if act.nargs == 0 else f"{opt} {act.metavar or act.dest.upper()}"  # nargs 0: a flag such as --archive takes no value
        parts.append(piece if act.required else f"[{piece}]")
    return " ".join(parts)
