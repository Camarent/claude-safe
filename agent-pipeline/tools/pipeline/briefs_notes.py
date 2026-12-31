"""Note builders for the dev, fix and reviewer briefs: the gate, lead, affected, complexity, db-start and docs-ownership lines a brief carries when the task text calls for them."""

import ast
import os
import re
from pathlib import Path

from . import maincheck
from .briefs_leads import PATTERN_RE
from .configuration import (
    AFFECTED_RUN_MAX,
    AFFECTED_SOURCE_ROOT,
    CLAUDE_FILE,
    DB_START_PREFIX,
    DEV_FORMAT_CMD_KEY,
    DEV_GATE_FULL_CMDS_KEY,
    DONE_PROOF_NOTE,
    EV_REPORT,
    GATE_TIMEOUT_S,
    GUIDELINES_KEY,
    GUIDELINES_NOTE,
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
    tool_cmd,
)
from .configuration.verdicts import DEV, FAIL, PASS, ROLES
from .guidelines import served
from .plan_check_task import lead_verified_lines
from .plan_files import paths_in, task_affected_tests
from .report_preflight import TEST_FILE, done_line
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


TASK_GATES_NOTE = (
    " Run your task's own `Test:` lines and the tests of the code you touch while you work; if you know of tests elsewhere that your change could affect, run those too."
    " Do not run the full suite: the driver runs the full gate set after you finish and sends any failure back to you with its output."
)


BUILD_FIRST_NOTE = " For reference, the gates the driver runs: {names}. When your change touches source that a build gate compiles into an artifact, run only the build part of that gate before any test that loads the artifact: a test run on a stale build fails for no reason of yours. Do not run the other gates."


def gates_note(a) -> str:
    """Dev brief text naming the project's gates from pipeline.json (empty when none): run each before DONE, report a `Gates:` line."""
    cfg = project(getattr(a, "dir", "."))
    gates = gates_of(cfg)
    if not gates:
        return ""
    names = "; ".join(f"{g['name']}: `{g['cmd']}`" for g in gates)
    if driver_gates_on(cfg):
        return TASK_GATES_NOTE + BUILD_FIRST_NOTE.format(names=names)
    return f" Before DONE run the full gate set, every gate below and none skipped silently ({names}); your report carries one `Gates:` line with each gate RAN or SKIPPED and its result. A negated test uses `! grep`."


DEV_FULL_GATE_NOTE = (  # dev brief: the full gate runs after the dev reports, never in the dev's own Bash call
    " Never run a full gate command in your own Bash call{cmds}: run only your task's Test line and the files it names. The driver runs the full gate after you report."
)


DEV_TIMEOUT_NOTE = " A Bash call that hits the agent tool timeout ({timeout} s) is never a reason to report BLOCKED: report DONE with the Test line result and say the full gate is the driver's."


def dev_gate_note(a) -> str:
    """Dev brief text: no full gate in the dev's own Bash call (names those of `dev_gate_full_cmds`), and a timed-out call is DONE, not BLOCKED."""
    cmds = project(getattr(a, "dir", "."))[DEV_GATE_FULL_CMDS_KEY]
    named = f" ({', '.join(f'`{c}`' for c in cmds)})" if cmds else ""
    return DEV_FULL_GATE_NOTE.format(cmds=named) + DEV_TIMEOUT_NOTE.format(timeout=GATE_TIMEOUT_S)


DEV_FORMAT_NOTE = " Format the files you changed with `{cmd}` before you report."


def dev_format_note(a) -> str:
    """Dev brief text: the project formatter (pipeline.json `dev_format_cmd`) for the files the dev changed, or '' when none is set."""
    cmd = project(getattr(a, "dir", "."))[DEV_FORMAT_CMD_KEY]
    return DEV_FORMAT_NOTE.format(cmd=cmd) if cmd else ""


AFFECTED_DEV = (
    " Affected tests (hint, may be incomplete): {named}. Check them first; update them if the new behavior is intended."
    " {run}"
    " After the Test line passes, run the tests that import each changed module (`{affected} <changed paths>`) and fix the ones your change breaks."
)

AFFECTED_RUN_ALL = " Run every Affected test in one {wrapper} command with your Test line's runner: {files}."
AFFECTED_RUN_FIRST = " Run the first {cap} Affected tests in one {wrapper} command with your Test line's runner: {files}. The other {rest} run at the gate."


AFFECTED_REVIEW = (
    " Check that test changes match the task's Done and do not weaken a check."
    " A test the dev changed outside Affected tests is checked for intent, not rejected for being outside the list."
)


NOT_RUN_REVIEW_NOTE = (
    " {lines}. The pipeline did not run these files, so nothing says that they pass. Run the ones that matter for this task yourself, with the project's"
    " own command for them (its readme, build files or CI name it), also when a sentence above says not to rerun tests. A red one is a finding. List each"
    " file in your report as run (with the result) or not run (with the reason)."
)


def lead_note(task_file) -> str:
    """Brief sentence for a task file with lead-verified Done or Test lines, else ''. The lines are not named: the dev skips them, the driver runs them."""
    n = len(lead_verified_lines(read_text(task_file)))
    return f" {n} line(s) of the task file are marked lead-verified: not yours to run or to count as criteria; the driver runs them after you." if n else ""


def affected_note(task_file, text) -> str:
    """Brief sentence for a task file with an `Affected tests:` line, else ''. TEXT is the sentence template."""
    named = task_affected_tests(Path(task_file).read_text(encoding="utf-8", errors="replace")) if os.path.isfile(task_file) else ""
    if not named:
        return ""
    files = [f.strip() for f in named.split(",") if f.strip()]
    if len(files) <= AFFECTED_RUN_MAX:
        run = AFFECTED_RUN_ALL.format(wrapper=QRUN_WRAPPER, files=" ".join(files))
    else:
        run = AFFECTED_RUN_FIRST.format(
            wrapper=QRUN_WRAPPER, cap=AFFECTED_RUN_MAX, rest=len(files) - AFFECTED_RUN_MAX, files=" ".join(files[:AFFECTED_RUN_MAX])
        )
    return text.format(named=named, run=run, affected=f"{tool_cmd('pipeline/affected.py')} --root {AFFECTED_SOURCE_ROOT}")


def guidelines_note(task_file, ws) -> str:
    """Brief sentence naming the guideline files for the task's predicted paths (base.md plus the language files, pipeline.json `guidelines` overriding the names)."""
    overrides = project(ws).get(GUIDELINES_KEY) or {}
    return GUIDELINES_NOTE.format(files=" ".join(served(paths_in(read_text(task_file)), overrides=overrides)))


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


TOOLING_BLOCKED_NOTE = " A BLOCKED on a tooling failure names the cause: the tool, the command and the error line."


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


DOCS_OWNER_NOTE = (
    " Docs belong to the docs step: never edit a doc (a .md file or under docs/) in this task, unless the task's Predicted paths name that doc;"
    " the final-docs step of the feature does."
)


DEV_CITE_NOTE = " Never cite line numbers of a file this task splits or moves code out of: cite the symbol."


LIZARD_NOTE = (
    " The limits come from AUDIT.md and the gates run lizard: on a retry after a red lizard gate split the function, do not raise a limit;"
    " edit AUDIT.md only when the task lists it."
)


CI_DRIFT_NOTE = (
    " The task mentions ci_drift_ignore: change only the ci_drift_ignore list in pipeline.json, one entry as the pr-ready message hints, never a gate."
)


PUBLIC_WORDS_NOTE = (
    " The task mentions public-words: hits that match the baseline file are old; skip them and write one line"
    " 'old public-words hits skipped: <count from the scan>' in the report; fix only new hits."
)


REMOVED_WORD_NOTE = (
    " The task takes a word or name out: before the report run `git grep -n -i -w '<word>' -- <each source file you changed or moved>` for each such word,"
    " also in docstrings, comments, help texts and messages. Fix every hit, or list it in the report as `word left: <file> <why it stays>`;"
    " with no hit left write `word left: none`."
)
REMOVED_WORD_RE = re.compile(
    r"\b(?:drop|remove|retire|replace)(?:s|d|ped)?\b[^.\n]{0,80}?\b(?:wording|terms?|words?)\b"
    r"|\b(?:drop|remove|retire|replace|delete)(?:s|d|ped)?\b[^.\n]{0,40}?\b(?:mentions?|occurrences?|traces?) of\b"
    r"|\bno longer (?:says?|mentions?|reads?|names?)\b"
    r"|\brenam(?:e|es|ed) (?:\S+ ){0,2}to\b|\bno (?:[\w-]+ ){0,3}wording\b",
    re.IGNORECASE,
)


def removed_word_note(task_file) -> str:
    """Dev brief line for a task whose title, Goal or Done takes a word or name out of the text: the search that lists what is left; '' otherwise."""
    lines = read_text(task_file).splitlines()
    return REMOVED_WORD_NOTE if any(REMOVED_WORD_RE.search(line) for line in lines if line.startswith(("# ", "Goal:", "Done:"))) else ""


MUTATION_NOTE = " Name the mutation in the report as `mutation: <what was changed, or none>` before reporting; replace the placeholder with your text, the preflight rejects it unfilled."


def mentions(paths, words) -> bool:
    """True when any existing file in paths contains one of words (case-sensitive)."""
    return any(any(w in read_text(p) for w in words) for p in paths if p and os.path.isfile(p))


DOCS_EDIT_NOTE = " No docs task in this stage: name the docs your change makes stale (README, docs/) in your report."


DOCS_READ_ONLY_NAMES = {"CLAUDE.md"}  # files every task reads as context


DOCS_READ_ONLY_DIRS = (".notes/", ".work/")  # run notes and task files: context, never a docs edit


DOCS_TOKEN_RE = re.compile(r"[\w.\-/]+")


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


def docs_owner_note(task_file) -> str:
    """The docs-step line for a task that does not own the docs itself; '' for a docs task, which must write its docs."""
    return "" if owns_docs(read_text(task_file)) else DOCS_OWNER_NOTE


def mutation_note(task_file) -> str:
    """The mutation-name line only when the task's Done line asks a mutation or a predicted path is a test file; '' otherwise."""
    text = read_text(task_file)
    asked = re.search(r"\bmutation\b", done_line(text), re.I)
    tests = any(TEST_FILE.search(p) for p in paths_in(text))
    return MUTATION_NOTE if asked or tests else ""


def done_proof_note(task_file) -> str:
    """Reviewer and rework brief sentence: where a Done item's proof comes from, and the task file to name when that proof is not in the diff."""
    return DONE_PROOF_NOTE.format(path=task_file)


def scope_review_note(a, task_id) -> str:
    """Reviewer brief sentence naming the task's scope-list report in the stage's reports folder (the files changed outside the Predicted paths)."""
    path = os.path.join(os.path.abspath(getattr(a, "dir", ".")), WORK_DIR, a.stage, REPORTS_DIR, SCOPE_REPORT_NAME.format(task=task_id))
    return SCOPE_REVIEW_NOTE.format(path=path)
