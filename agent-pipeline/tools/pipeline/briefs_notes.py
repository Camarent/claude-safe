"""Note builders for the dev, fix and reviewer briefs: the gate, lead, affected, complexity and db-start lines a brief carries when the task text calls for them."""

import ast
import os
import re
from pathlib import Path

from . import maincheck, red_allowance
from .briefs_leads import PATTERN_RE
from .configuration import (
    AFFECTED_RUN_MAX,
    AFFECTED_SOURCE_ROOT,
    BRIEF_TURNS_RE,
    CLAUDE_FILE,
    DB_START_PREFIX,
    DEV_FORMAT_CMD_KEY,
    DONE_PROOF_NOTE,
    EV_REPORT,
    GUIDELINES_KEY,
    LEAD_NOTE_CHARS,
    MAIN_DIRT_REWORK_NOTE,
    QRUN_WRAPPER,
    REPORTS_DIR,
    SCOPE_REPORT_NAME,
    SCOPE_REVIEW_NOTE,
    WORK_DIR,
    driver_gates_on,
    gates_of,
    project,
    repo_path,
    tool_cmd,
)
from .configuration.handoff import GUIDELINES_HEAD, GUIDELINES_POINTER, TASK_TEXT_END, TASK_TEXT_HEAD, TASK_TEXT_NONE
from .configuration.red_brief import RED_SCOPE_NOTE
from .configuration.verdicts import DEV, FAIL, PASS, ROLES
from .guidelines import served, text_of
from .plan_check_task import lead_verified_lines
from .plan_files import paths_in, task_affected_tests
from .project_commands import driver_commands
from .task_text import field
from .util import read_text


def pattern_header_note(root, task_file) -> str:
    """Dev brief lines with the import and sys.path header of the task's Pattern file when that file is a test file, else ''."""
    m = PATTERN_RE.search(read_text(task_file))
    rel = m[1] if m else ""
    name = os.path.basename(rel)
    if not (name.startswith("test_") and name.endswith(".py")):
        return ""
    base = os.path.realpath(root)
    try:
        full = os.path.realpath(os.path.join(base, rel))
        if os.path.commonpath([base, full]) != base:  # an absolute or `../` Pattern path never reads outside the repo
            return ""
        src = read_text(full)
        tree = ast.parse(src)
    except (ValueError, OSError, SyntaxError):  # bad path text (NUL byte), unreadable or broken pattern file: no header, the dev still reads the file itself
        return ""
    lines = src.splitlines()
    stmts = [
        "\n".join(lines[node.lineno - 1 : node.end_lineno])
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
        or (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and ast.unparse(node.value.func).startswith("sys.path"))
    ]
    if not stmts:
        return ""
    return (
        f" The Pattern test file {rel} starts with these import and sys.path lines (copy them into any new test file of the same kind):\n"
        + "\n".join(stmts)
        + "\n"
    )


REVIEW_PRODUCER_NOTE = " Before a finding about data that another module produces, read the producing code and cite it as `path:line`."


BUILD_FIRST_NOTE = " The driver runs these gates after you report, not you: {names}. When your change touches source that a build gate compiles into an artifact, run only the build part of that gate before any test that loads the artifact: a test run on a stale build fails for no reason of yours."


# dev brief of a project without gates: no script checks the task, so the dev does
PROJECT_CHECK_NOTE = (
    " No driver gate checks this task: the project check command (TEAM.md, CLAUDE.md or README names it) must be green before DONE,"
    " unless this brief lists it as a full gate command."
)


def gates_note(a) -> str:
    """Dev brief text naming the project's gates from pipeline.json: the driver runs them, or, without driver gates, the dev runs each before DONE and reports a
    `Gates:` line. No gates: the dev runs the project check command."""
    cfg = project(getattr(a, "dir", "."))
    gates = gates_of(cfg)
    if not gates:
        return PROJECT_CHECK_NOTE
    names = "; ".join(f"{g['name']}: `{g['cmd']}`" for g in gates)
    if driver_gates_on(cfg):
        return BUILD_FIRST_NOTE.format(names=names)
    return f" Before DONE run the full gate set, every gate below and none skipped silently ({names}); your report carries one `Gates:` line with each gate RAN or SKIPPED and its result."


DEV_FULL_GATE_NOTE = " Full gate commands of this project, never in your own Bash call: {cmds}."


def dev_gate_note(a) -> str:
    """Dev brief text: the commands of the project's checks, which the driver runs and the dev never does (rule: agents/dev.md); '' when there are none."""
    cmds = driver_commands(project(getattr(a, "dir", ".")))
    return DEV_FULL_GATE_NOTE.format(cmds=", ".join(f"`{c}`" for c in cmds)) if cmds else ""


DEV_FORMAT_NOTE = " Format the files you changed with `{cmd}` before you report."


def dev_format_note(a) -> str:
    """Dev brief text: the project formatter (the setting `dev_format_cmd`) for the files the dev changed, or '' when none is set."""
    cmd = project(getattr(a, "dir", "."))[DEV_FORMAT_CMD_KEY]
    return DEV_FORMAT_NOTE.format(cmd=cmd) if cmd else ""


AFFECTED_DEV = " Affected tests (hint, may be incomplete): {named}. Check them first; update them if the new behavior is intended. {run}{importers}"
AFFECTED_IMPORTERS = " After the Test line passes, find the tests that import each changed module with `{affected} --root {root} <changed paths>` and run them."

AFFECTED_RUN_ALL = "Run every one of them in one {wrapper} command with your Test line's runner."
AFFECTED_RUN_FIRST = "Run the first {cap} of them in one {wrapper} command with your Test line's runner. The other {rest} run at the gate."


AFFECTED_REVIEW = (
    " Check that test changes match the task's Done and do not weaken a check."
    " A test the dev changed outside Affected tests is checked for intent, not rejected for being outside the list."
)


NOT_RUN_REVIEW_NOTE = (
    " {lines}. The pipeline did not run these files in full, so nothing says that all their tests pass. Run the ones that matter for this task yourself,"
    " with the project's own command for them (its readme, build files or CI name it), also when a sentence above says not to rerun tests. A red one is a"
    " finding. List each file in your report as run (with the result) or not run (with the reason)."
)


def lead_note(task_file) -> str:
    """Brief sentence for a task file with lead-verified Done or Test lines, else ''. The lines are not named: the dev skips them, the driver runs them."""
    n = len(lead_verified_lines(read_text(task_file)))
    return f" {n} line(s) of the task file are marked lead-verified: not yours to run or to count as criteria; the driver runs them after you." if n else ""


def affected_note(task_file, text, ws="") -> str:
    """Brief sentence for a task file with an `Affected tests:` line, else ''. TEXT is the sentence template. The importer search is named only when the
    repo in WS holds the folder AFFECTED_SOURCE_ROOT."""
    named = task_affected_tests(Path(task_file).read_text(encoding="utf-8", errors="replace")) if os.path.isfile(task_file) else ""
    if not named:
        return ""
    count = len([f for f in named.split(",") if f.strip()])
    rest = count - AFFECTED_RUN_MAX
    run = AFFECTED_RUN_FIRST.format(wrapper=QRUN_WRAPPER, cap=AFFECTED_RUN_MAX, rest=rest) if rest > 0 else AFFECTED_RUN_ALL.format(wrapper=QRUN_WRAPPER)
    root = AFFECTED_SOURCE_ROOT if ws else ""
    importers = (
        AFFECTED_IMPORTERS.format(affected=tool_cmd("pipeline/affected.py"), root=root) if root and os.path.isdir(os.path.join(repo_path(ws), root)) else ""
    )
    return text.format(named=named, run=run, importers=importers)


def _guideline_files(task_file, ws) -> list[str]:
    """-> the guideline files for the task's predicted paths: base.md, then the language files (pipeline.json `guidelines` overrides the names)."""
    return served(paths_in(read_text(task_file)), overrides=project(ws).get(GUIDELINES_KEY) or {})


def guidelines_note(task_file, ws) -> str:
    """Dev brief part with the whole text of the guideline files for the task's predicted paths."""
    return f"\n{GUIDELINES_HEAD}\n{text_of(_guideline_files(task_file, ws))}"


def guidelines_pointer(task_file, ws) -> str:
    """Reviewer brief sentence that names those files."""
    return GUIDELINES_POINTER.format(files=" ".join(_guideline_files(task_file, ws)))


def without_estimate(task_text: str) -> str:
    """-> TASK_TEXT without the planner's `turns <= N` line: it sizes the task for the plan, and a dev that reads it stops at N with work left."""
    return re.sub(rf"(?m){BRIEF_TURNS_RE}\n?", "", task_text)


def task_part(task_file) -> str:
    """Brief part with the task text, all but the planner's size estimate."""
    return f"\n{TASK_TEXT_HEAD.format(path=task_file)}\n{without_estimate(read_text(task_file)).strip() or TASK_TEXT_NONE}\n{TASK_TEXT_END}\n"


def last_report_file(evs, tid) -> str:
    """Path of the task's newest report file that still exists, "" when none."""
    for e in reversed([e for e in evs if e.get("task") == tid and e["ev"] == EV_REPORT]):
        if e.get("file") and os.path.isfile(e["file"]):
            return e["file"]
    return ""


def lead_note_line(note, report_file) -> str:
    """The line in front of a lead-retry brief. With an existing report the agent gets its path (the findings stay there, not pasted) and the first line of the note."""
    if not report_file:
        return f"Lead note (read first): {note}"
    return f"Lead note (read first): the findings of the last try are in {report_file}; read that file, they are not pasted here. {note[:LEAD_NOTE_CHARS]}"


# The dev verdict words come from ROLES; PASS and FAIL in the quoted review are the reviewer's.
REWORK_VERDICT_NOTE = (
    " Your verdict words are {dev} (the dev role in ROLES). {pass_word} and {fail_word} in the quoted review belong to the reviewer, not to you."
)


def rework_note(rework_file, main_dirt=False) -> str:
    """Dev brief lines for a rework: the findings of the rework file verbatim, with the rule to fix all of them in one pass. "" without a rework file.
    MAIN_DIRT (main_dirt True) adds the worktree-relative path rule."""
    if not rework_file:
        return ""
    dirt_line = MAIN_DIRT_REWORK_NOTE if main_dirt else ""
    if not os.path.isfile(rework_file):  # the file is gone: the path alone still names the findings
        return f" Rework: fix the findings in {rework_file} first. Fix ALL of them in one pass.{dirt_line}"
    verdict_line = REWORK_VERDICT_NOTE.format(dev=" | ".join(ROLES[DEV][0]), pass_word=PASS, fail_word=FAIL)
    head = f" Rework: fix the findings in {rework_file} first. Fix ALL of them in one pass.{verdict_line} They are verbatim below:"
    return f"{head}\n{read_text(rework_file)}\n{dirt_line}"


def main_dirt_report(rework_file) -> bool:
    """True when the rework file holds a MAIN-DIRT note (the main checkout changed while the task ran)."""
    return bool(rework_file) and os.path.isfile(rework_file) and any(maincheck.dirt(line) for line in read_text(rework_file).splitlines())


def db_start_note(a) -> str:
    """Dev brief line `DB start: <cmd>` from the `db-start:` line of the workspace CLAUDE.md, "" when there is none."""
    for line in read_text(os.path.join(getattr(a, "dir", "."), CLAUDE_FILE)).splitlines():
        if line.startswith(DB_START_PREFIX):
            return f"\nDB start: {line[len(DB_START_PREFIX) :].strip()}"
    return ""


COMPLEXITY_RE = re.compile(r"\bCCN\b")


COMPLEXITY_NOTE = " Your task's Goal or Done mentions CCN: never run `cs-audit`; the gates run it."


DEVTOOLS_NOTE = (
    " Your task's Done names a tool output: read it with `cs-devtools <tool> <paths>` (one tool of the AUDIT.md audit-tools block);"
    " never run `cs-audit`; the gates run it."
)


TOOL_OUTPUT_RE = re.compile(r"\b(CCN|lizard|vulture|bandit)\b")


def complexity_note(task_file) -> str:
    """Dev brief line for the task's Done: `cs-devtools <tool> <paths>` when Done names a tool output; else `cs-audit` forbidden
    when the Goal: or Done: line mentions CCN; '' otherwise."""
    lines = read_text(task_file).splitlines()
    if any(TOOL_OUTPUT_RE.search(line) for line in lines if line.startswith("Done:")):
        return DEVTOOLS_NOTE
    return COMPLEXITY_NOTE if any(COMPLEXITY_RE.search(line) for line in lines if line.startswith(("Goal:", "Done:"))) else ""


LIZARD_NOTE = (
    " The limits come from AUDIT.md and the gates run lizard: on a retry after a red lizard gate split the function, do not raise a limit;"
    " edit AUDIT.md only when the task lists it."
)


CI_DRIFT_NOTE = (
    " The task is about a CI-only command: change only the `only` list of `ci` in pipeline.json, one entry as the pr-ready message hints, never a gate."
)


PUBLIC_WORDS_NOTE = (
    " The task mentions public-words: hits that match the baseline file are old; skip them and write one line"
    " 'old public-words hits skipped: <count from the scan>' in the report; fix only new hits."
)


def mentions(paths, words) -> bool:
    """True when any existing file in paths contains one of words (case-sensitive)."""
    return any(any(w in read_text(p) for w in words) for p in paths if p and os.path.isfile(p))


DOCS_EDIT_NOTE = " No docs task in this stage: name the docs your change makes stale (README, docs/) in your report."


DOCS_READ_ONLY_NAMES = {"CLAUDE.md"}  # files every task reads as context


DOCS_READ_ONLY_DIRS = (".notes/", ".work/")  # run notes and task files: context, never a docs edit


DOCS_TOKEN_RE = re.compile(r"[\w.\-/]+")


READ_FILES_NOTE = (  # dev brief, between the code map and the task text, which name the files
    "\nRead the files named below with the Read tool, several Read calls in one turn: one Bash call with several `cat` or `sed -n` parts is refused.\n"
)


def is_docs_path(tok) -> bool:
    # Read-only context (CLAUDE.md, run notes, the work folder) is cited freely; any other .md, bare or in a folder, is a doc a task may edit.
    if tok.rsplit("/", 1)[-1] in DOCS_READ_ONLY_NAMES or tok.startswith(DOCS_READ_ONLY_DIRS):
        return False
    return tok.startswith("docs/") or "/docs/" in tok or tok.endswith(".md")


def docs_written(text) -> set[str]:
    """-> the docs paths (a token under docs/ or ending .md; CLAUDE.md, .notes/ and .work/ paths are read-only context and exempt) on the Predicted paths and Outputs fields of a task file's TEXT."""
    lines = [", ".join(paths_in(text)), *field(text, "Outputs")]
    toks = (t.rstrip(".") for line in lines for t in DOCS_TOKEN_RE.findall(line))
    return {t for t in toks if is_docs_path(t)}


def owns_docs(text) -> bool:
    """True when every Predicted path of a task file's TEXT is a doc (`*.md` or under docs/): that task owns the docs."""
    paths = paths_in(text)
    return bool(paths) and all(p in docs_written(text) for p in paths)


def stage_has_docs_task(task_file) -> bool:
    """True when a task file next to task_file owns the docs (see owns_docs)."""
    d = os.path.dirname(task_file)
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if (re.fullmatch(r"task-\d+\.md", name) or name == os.path.basename(task_file)) and owns_docs(read_text(os.path.join(d, name))):
            return True
    return False


def done_proof_note(task_file) -> str:
    """Reviewer brief sentence: where a Done item's proof comes from, and the task file to name when that proof is not in the diff."""
    return DONE_PROOF_NOTE.format(path=task_file)


def scope_review_note(a, task_id) -> str:
    """Reviewer brief sentence naming the task's scope-list report in the stage's reports folder (the files changed outside the Predicted paths), when the
    scope step wrote one."""
    path = os.path.join(os.path.abspath(getattr(a, "dir", ".")), WORK_DIR, a.stage, REPORTS_DIR, SCOPE_REPORT_NAME.format(task=task_id))
    return (SCOPE_REVIEW_NOTE.format(path=path) if os.path.isfile(path) else "") + _red_scope_note(a, task_id)


def _red_scope_note(a, task_id) -> str:
    """Reviewer brief sentence on the fix of a red that was there before the task; "" when the newest rework brief of the task allows none."""
    found = red_allowance.newest(os.path.join(os.path.abspath(getattr(a, "dir", ".")), WORK_DIR, a.stage), task_id)
    return RED_SCOPE_NOTE.format(path=found[0]) if found else ""
