"""Lint of the note a `retry --note` gives the dev: the note must name the file and line to change (`path[:line]`); a note that names no path is refused. The paths it names are not checked against the task's Predicted paths (the scope is soft)."""

import os
import re

from .configuration import EV_RETRY, RETRY_NOTE_DIR, RETRY_NOTE_MAX, SCRIPT

# a path token: optional folders, then either a name with an extension and an optional `:line`,
# or an extensionless name (`Makefile:12`, `scripts/dev:3`) that must carry a `:line` (so `10:30` is no path),
# or a dotfile (`.gitignore`, a folder-led `.claude/x`, `.github/x:3`): a bare leading-dot word needs a known dotfile name
PATH_RE = re.compile(r"(?<![\w/.-])(?:[\w.-]+(?:/[\w.-]+)*\.\w+(?::\d+)?|[A-Za-z_][\w.-]*(?:/[\w.-]+)*:\d+|\.[a-z][\w.-]*(?:/[\w.-]+)*(?::\d+)?)(?![\w/-])")
KNOWN_EXT = frozenset(
    [
        "py",
        "sh",
        "md",
        "json",
        "jsonl",
        "js",
        "mjs",
        "ts",
        "tsx",
        "jsx",
        "toml",
        "yml",
        "yaml",
        "txt",
        "cfg",
        "ini",
        "rs",
        "go",
        "c",
        "h",
        "cpp",
        "java",
        "html",
        "css",
        "sql",
        "lock",
    ]
)
KNOWN_DOTFILES = frozenset([".gitignore", ".gitattributes", ".editorconfig", ".coveragerc", ".dockerignore", ".npmrc", ".nvmrc"])
ALLOWED_FORM = 'retry --note "edit <path>:<line> <what to change>"'


def _is_path(token) -> bool:
    """True when TOKEN looks like a file: it has a folder part, a `:line` suffix, is a known dotfile name (`.gitignore`) or has a known extension (so `2.0x`, `e.g`, `v1.2`, prose `.map` are not paths)."""
    return "/" in token or ":" in token or token in KNOWN_DOTFILES or token.rsplit(".", 1)[-1].lower() in KNOWN_EXT


def path_tokens(text) -> list[str]:
    """-> the path tokens of TEXT, without their `:line` part, in order."""
    return [m[0].split(":", 1)[0] for m in PATH_RE.finditer(text) if _is_path(m[0])]


def same_path(a, b) -> bool:
    """True when path tokens A and B name the same file (one is the tail of the other: `pipeline/x.py` and `agent-pipeline/tools/pipeline/x.py`)."""
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


def latest_note(evs, task) -> str:
    """-> the note of the newest `retry` event of TASK in EVS (the orch log records), "" when none.
    The marker of a script step that runs again is skipped: it is no note to the dev and would hide the lead's."""
    return next((e.get("note") for e in reversed([e for e in evs if e.get("task") == task and e["ev"] == EV_RETRY and e.get("from") != SCRIPT])), "")


def refused(note) -> bool:
    """True when NOTE names no path[:line]: the retry is refused."""
    return not path_tokens(note)


def stale_plan_gap(task_path, gap_report) -> list[str]:
    """-> a warning when GAP_REPORT (the task's latest dev report, which holds a PLAN GAP line) is not older than the task file TASK_PATH: the plan was not fixed, a retry repeats the gap. [] otherwise."""
    if not task_path or not gap_report or os.path.getmtime(task_path) > os.path.getmtime(gap_report):
        return []
    return [f"orch: warning: the dev reported PLAN GAP ({gap_report}) and {task_path} is not changed since: edit the task file to close the gap, then retry"]


def note_rules(folder) -> str:
    """-> the rules a refused retry note is told: the path[:line] rule, the length limit RETRY_NOTE_MAX and the --note-file route through FOLDER (the stage notes folder)."""
    return f"a note names a file and line (path[:line]); it is at most {RETRY_NOTE_MAX} chars, a longer value goes in a file under {folder}, passed with --note-file"


def refusal(note, _task_text_value, task_path="") -> str:
    """-> the refusal message for the retry NOTE, or "" when the note may go to the dev: it names at least one path[:line]. Any path it names is accepted, inside or outside the Predicted paths (the scope is soft)."""
    if refused(note):
        return f"orch: retry note refused: it names no file (path[:line]). Allowed form: {ALLOWED_FORM}. {note_rules(RETRY_NOTE_DIR.format(stage='<stage>'))}"
    return ""


def lint(note, _task_text_value, task_path="", gap_report="") -> list[str]:
    """-> advisory warnings for the retry NOTE given the task file text TASK_TEXT (file TASK_PATH) and the PLAN GAP report GAP_REPORT: a stale PLAN GAP, or a note that names only the task file. A refused note is reported by refusal, not here."""
    out = stale_plan_gap(task_path, gap_report)
    paths = list(dict.fromkeys(path_tokens(note)))
    if task_path and paths and all(same_path(p, task_path) for p in paths):
        out.append(
            f"orch: warning: retry note names only the task file {task_path}, which the dev cannot see: not self-contained; name the file and line the dev must change"
        )
    return out
