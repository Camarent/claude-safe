#!/usr/bin/env python3
"""Report preflight by script: the dev report is checked against the task's `Done:` line before the local pre-review and the paid reviewer.
A Done line that names a tool (vulture, lizard, madge, knip) the report has no output of, asks a mutation the report does not name, or asks a
candidate list the report lacks, is a FAIL: the dev reworks it with the messages, no review round.
A changed test file (`--changed`) without a named mutation is a message too.

    python3 -I /root/.claude/tools/pipeline/report_preflight.py --brief PATH --report PATH [--changed PATH ...] [--earlier PATH ...]

Prints `VERDICT: DONE` (nothing to check, or every rule holds) or `VERDICT: FAIL` plus one message line per problem.
Imported by steps.py for the dispatch line."""

import argparse
import os
import re
import sys
from types import SimpleNamespace
from typing import Any

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir; the imports below need the tools dir
from pipeline import worktree_base
from pipeline.changed_select import changed_test_files
from pipeline.configuration import (
    AFFECTED_TEST_CMD_KEY,
    DEV,
    DONE,
    EV_REPORT,
    FAIL,
    MUTATION_LABEL,
    ORCH_LOG,
    VERDICT_PREFIX,
    VERIFY_REPORT_FILE_PATTERN,
    WORK_DIR,
    project,
)
from pipeline.configuration import PREFLIGHT_WHY as PREFLIGHT_WHY  # re-exported: steps_review.py and the tests import it from here
from pipeline.file_commands import is_test_file
from pipeline.steps_history import history
from pipeline.task_text import done_block
from pipeline.util import read_jsonl, read_text, work_path
from pipeline.worktrees import task_diff

PREFLIGHT_TOOLS = ("vulture", "lizard", "madge", "knip")  # the audit tools of AUDIT.md: a Done line naming one needs its output in the report
MUTATION_NAMED = re.compile(
    rf"{re.escape(MUTATION_LABEL)}\s*[:\-]\s*(?!<)\S", re.I
)  # the report names the mutation it ran: `mutation: <what was changed>`; an unfilled `<...>` template placeholder does not count
VERIFY_REPORT_FILE = re.compile(VERIFY_REPORT_FILE_PATTERN)  # the file name retry --verify gives its own report; the label and pattern live in configuration
VERIFY_DONE_LINE = re.compile(rf"^{re.escape(VERDICT_PREFIX)}{re.escape(DONE)}\s*$", re.M)  # the verdict line of a green retry --verify report
CANDIDATE_WORD = re.compile(r"\bcandidates?\b", re.I)
DIFF_PATH = re.compile(r"^diff --git a/\S+ b/(\S+)", re.M)  # one per changed file of a `git diff` text
DELETED_FILE = re.compile(r"^deleted file mode ", re.M)  # a block of a `git diff` text that removes the file


def _names(word: str, text: str) -> bool:
    return re.search(rf"\b{word}\b", text, re.I) is not None


def diff_paths(diff: str) -> list[str]:
    """-> the file paths a `git diff` text changes, in order; a deleted file has nothing to mutate and is left out."""
    blocks = re.split(r"(?m)^(?=diff --git )", diff)
    return [m.group(1) for b in blocks if not DELETED_FILE.search(b) and (m := DIFF_PATH.match(b))]


def changed_tests(a: Any, task_id: str) -> list[str]:
    """-> the test files (file_commands.is_test_file) the task's work changes, as far as it is committed on the job branch."""
    value = project(a.dir).get(AFFECTED_TEST_CMD_KEY)
    return [p for p in diff_paths(task_diff(a, task_id)) if is_test_file(value, p)]


def _uncommitted_tests(a: Any, task_id: str) -> list[str]:
    """-> the test files changed in the job worktrees of the task and not committed yet."""
    value = project(a.dir).get(AFFECTED_TEST_CMD_KEY)
    info = worktree_base.live_job(a.dir, a.stage, task_id)
    trees = worktree_base.job_worktrees(info).values() if info else ()
    return [p for tree in trees for p in changed_test_files(tree, "HEAD")[0] if is_test_file(value, p)]


def _tool_msgs(done_text: str, report_text: str) -> list[str]:
    """-> one message per audit tool the Done line names and the report has no output of."""
    return [
        f"the Done line names {tool}; the report has no {tool} output" for tool in PREFLIGHT_TOOLS if _names(tool, done_text) and not _names(tool, report_text)
    ]


def _mutation_msgs(done_text: str, report_text: str, tests: list[str], verify: bool = False, earlier: list[str] | tuple[str, ...] = ()) -> list[str]:
    """-> one message when the Done line asks a mutation or a test file changed, and neither the report nor an earlier dev report of the task names a mutation. The retry --verify report (`verify`) is exempt."""
    asked = _names("mutation", done_text)
    named = MUTATION_NAMED.search(report_text) or any(MUTATION_NAMED.search(text) for text in earlier)
    if not (asked or tests) or named or verify:
        return []
    why = "the Done line asks a mutation" if asked else "a changed test (" + ", ".join(tests) + ")"
    return [f"{why}; the report names none (`mutation: <what was changed>`)"]


def check(
    done_text: str,
    report_text: str,
    changed: list[str] | tuple[str, ...] = (),
    report_name: str = "",
    earlier: list[str] | tuple[str, ...] = (),
) -> list[str]:
    """-> one message per rule the dev report breaks against the Done line text and the changed test files CHANGED; [] when every rule holds or the Done line asks nothing. `report_name` is the report's file name: a retry --verify report is exempt from the mutation rule. `earlier` holds the texts of the task's earlier dev reports: a mutation named in one of them counts for the mutation rule only."""
    verify = VERIFY_REPORT_FILE.fullmatch(report_name) is not None and VERIFY_DONE_LINE.search(report_text) is not None
    msgs = _tool_msgs(done_text, report_text) + _mutation_msgs(done_text, report_text, list(changed), verify, earlier)
    if CANDIDATE_WORD.search(done_text) and not CANDIDATE_WORD.search(report_text):
        msgs.append("the Done line asks a candidate list; the report has none")
    return msgs


def done_line(brief_text: str) -> str:
    """-> the text of the task brief's `Done:` block(s), every criterion line of it, or '' when the brief has none."""
    return "\n".join(line.strip() for line in done_block(brief_text))


def earlier_dev_reports(events: list[dict], report: str) -> list[str]:
    """-> the files of the dev reports in EVENTS (the events of one task) other than REPORT, each once, in order."""
    files = [e["file"] for e in events if e.get("ev") == EV_REPORT and e.get("role") == DEV and e.get("file")]
    return [f for f in dict.fromkeys(files) if f != report]


def _read_earlier(paths: list[str]) -> list[str]:
    """-> the text of each earlier dev report that exists; a missing file names no mutation and is skipped."""
    texts = []
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                texts.append(f.read())
        except FileNotFoundError:
            continue
    return texts


def missing_in(path: str, task: str, report_text: str) -> list[str]:
    """-> the messages of `check` for REPORT_TEXT, the DONE report of a dev on TASK that is about to be written to PATH, a file of a stage's reports
    folder. The brief, the job diff and the event log are those of that stage. [] when the task has no brief or no Done line.
    ConfigError when pipeline.json is broken, RuntimeError when the list of job worktrees is."""
    root, _, rest = os.path.abspath(path).rpartition(f"{os.sep}{WORK_DIR}{os.sep}")
    stage = os.path.dirname(os.path.dirname(rest))
    folder = os.path.join(root, WORK_DIR, stage)
    done = done_line(read_text(work_path(folder, task + ".md")))
    if not (task and stage and done):
        return []
    events = history(read_jsonl(os.path.join(folder, ORCH_LOG), quiet=True), task)  # what the driver's own check reads
    a = SimpleNamespace(dir=root, stage=stage)
    changed = list(dict.fromkeys([*changed_tests(a, task), *_uncommitted_tests(a, task)]))  # a dev may report before the commit
    return check(done, report_text, changed, os.path.basename(path), _read_earlier(earlier_dev_reports(events, path)))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Report preflight by script: the dev report against the task's Done line.")
    p.add_argument("--brief", required=True)
    p.add_argument("--report", required=True)
    p.add_argument("--changed", action="append", default=[], help="a test file the task's diff changes (repeat per file)")
    p.add_argument("--earlier", action="append", default=[], help="an earlier dev report of the task (repeat per file); a mutation it names counts")
    a = p.parse_args(argv)
    with open(a.brief, encoding="utf-8", errors="replace") as f:
        done = done_line(f.read())
    with open(a.report, encoding="utf-8", errors="replace") as f:
        report = f.read()
    msgs = check(done, report, a.changed, os.path.basename(a.report), _read_earlier(a.earlier)) if done else []
    print(f"{VERDICT_PREFIX}{FAIL if msgs else DONE}")
    print("\n".join(msgs) or "report preflight: every Done rule holds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
