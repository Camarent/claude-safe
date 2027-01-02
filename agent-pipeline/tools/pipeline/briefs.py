"""Task briefs: the dev and reviewer prompts, code leads and the script-driven switches they read."""

import os
import re
import shlex
import sys
from pathlib import Path

from . import claim_map, entry_split, fallout, fix_cover, gitx, handoff, linkguard, maincheck, review_rounds
from .briefs_leads import (  # re-exported: the names moved out of this module
    PATTERN_RE as PATTERN_RE,
)
from .briefs_leads import (
    code_map as code_map,
)
from .briefs_leads import (
    drop_stale_leads as drop_stale_leads,
)
from .briefs_leads import (
    leads_for as leads_for,
)
from .briefs_notes import (
    AFFECTED_DEV as AFFECTED_DEV,
)
from .briefs_notes import (
    AFFECTED_REVIEW as AFFECTED_REVIEW,
)
from .briefs_notes import (
    BUILD_FIRST_NOTE as BUILD_FIRST_NOTE,
)
from .briefs_notes import (
    CI_DRIFT_NOTE as CI_DRIFT_NOTE,
)
from .briefs_notes import (
    COMPLEXITY_NOTE as COMPLEXITY_NOTE,
)
from .briefs_notes import (
    COMPLEXITY_RE as COMPLEXITY_RE,
)
from .briefs_notes import (
    DEV_FORMAT_NOTE as DEV_FORMAT_NOTE,
)
from .briefs_notes import (
    DEV_FULL_GATE_NOTE as DEV_FULL_GATE_NOTE,
)
from .briefs_notes import (
    DEVTOOLS_NOTE as DEVTOOLS_NOTE,
)
from .briefs_notes import (
    DOCS_EDIT_NOTE as DOCS_EDIT_NOTE,
)
from .briefs_notes import (
    DOCS_READ_ONLY_DIRS as DOCS_READ_ONLY_DIRS,
)
from .briefs_notes import (
    DOCS_READ_ONLY_NAMES as DOCS_READ_ONLY_NAMES,
)
from .briefs_notes import (
    DOCS_TOKEN_RE as DOCS_TOKEN_RE,
)
from .briefs_notes import (
    LIZARD_NOTE as LIZARD_NOTE,
)
from .briefs_notes import (
    NOT_RUN_REVIEW_NOTE as NOT_RUN_REVIEW_NOTE,
)
from .briefs_notes import (
    PUBLIC_WORDS_NOTE as PUBLIC_WORDS_NOTE,
)
from .briefs_notes import (
    READ_FILES_NOTE,
    REVIEW_PRODUCER_NOTE,
    done_proof_note,
    scope_review_note,
)
from .briefs_notes import (
    TOOL_OUTPUT_RE as TOOL_OUTPUT_RE,
)
from .briefs_notes import (
    affected_note as affected_note,
)
from .briefs_notes import (
    complexity_note as complexity_note,
)
from .briefs_notes import (
    db_start_note as db_start_note,
)
from .briefs_notes import (
    dev_format_note as dev_format_note,
)
from .briefs_notes import (
    dev_gate_note as dev_gate_note,
)
from .briefs_notes import (
    docs_written as docs_written,
)
from .briefs_notes import (
    gates_note as gates_note,
)
from .briefs_notes import (
    guidelines_note as guidelines_note,
)
from .briefs_notes import (
    guidelines_pointer as guidelines_pointer,
)
from .briefs_notes import (
    is_docs_path as is_docs_path,
)
from .briefs_notes import (
    last_report_file as last_report_file,
)
from .briefs_notes import (
    lead_note as lead_note,
)
from .briefs_notes import (
    lead_note_line as lead_note_line,
)
from .briefs_notes import (
    main_dirt_report as main_dirt_report,
)
from .briefs_notes import (
    mentions as mentions,
)
from .briefs_notes import (
    owns_docs as owns_docs,
)
from .briefs_notes import (
    pattern_header_note as pattern_header_note,
)
from .briefs_notes import (
    rework_note as rework_note,
)
from .briefs_notes import (
    stage_has_docs_task as stage_has_docs_task,
)
from .briefs_notes import (
    task_part as task_part,
)
from .briefs_text import BASH_NOTE, NO_CHECKOUT_NOTE, tail
from .changed_select import test_files
from .configuration import (
    AFFECTED_TEST_CMD_KEY,
    CAUSE_RELATED_TESTS,
    CAUSE_TEST_RUN,
    EV_REPORT,
    GATE_OUTPUT_CHARS,
    HEADLESS_GREP_NOTE,
    QRUN_WRAPPER,
    REPORTS_DIR,
    REVIEW_DOCS_MAX_TURNS,
    TASKS_FILE,
    UNRUN_FILE_NAME,
    WORK_DIR,
    WT_DIR,
    project,
    tool_cmd,
    work_branch,
)
from .configuration.handoff import HANDOFF_DEV_NOTE, REPORT_FIELDS_HEAD, SHARED_MARK
from .configuration.red_brief import RED_BRIEF_RE
from .configuration.review_ready import FALLOUT_DEV_NOTE, STILL_USED_KEY
from .configuration.status_marks import REPORT_PLACE_NOTE, STATUS_KEYS_TEXT
from .configuration.verdicts import DEV, REVIEWER, SCOUT
from .docs_join_check import task_join_notes
from .event_cause import script_ids
from .file_commands import NO_COMMAND, NOT_RUN_PREFIX, not_run_line
from .plan_report_claims import dev_report_prose_note, review_report_prose_note
from .report_preflight import earlier_dev_reports
from .shellwords import split_commands
from .steps_history import history
from .task_text import field
from .util import TOOLS, only_docs, read_text, strip_qrun_prefix, swallowed
from .verdicts import ROLES
from .worktrees import job_diff, job_info, review_note


def research_prompt(a, task, rid) -> str:
    """The brief of a `Type: research` task for the scout (read-only but for its own report): the task file is the checklist, the report text is the document
    that research_apply.py commits."""
    t = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage, f"{task['id']}.md")
    return (
        f"Stage {a.stage}: answer the research question of the task in {t} (read it there; index .work/{a.stage}/{TASKS_FILE}). Do its Goal and Steps; read "
        f"the tree only, never edit or delete."
        " The text of your report is the document the task names: a script commits it to the path of the task."
        " Cite upstream files (outside the repo) as `file.go line 87`: the word line goes between the name and the number, never a colon (`file.go:87`)."
        " BLOCKED when the question cannot be answered from the tree; then say why in the text." + tail(a, rid, "|".join(ROLES[SCOUT][0]), "the document")
    )


ENV_DRY_NO_CCN = "PIPELINE_DRY_NO_CCN"  # set by the dry-run walker: no job worktrees, no complexity gate (no worktrees there)


def read_head(a, name, n=600) -> str:
    try:
        return Path(os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage, name)).read_text(encoding="utf-8")[:n]
    except OSError:
        return ""


def _where(a, task):
    """Dev brief sentence on where to work: the script-made job worktrees when `worktrees` is on, else in place."""
    try:
        info = job_info(a, task["id"], create=True)
    except RuntimeError as e:  # no fallback to the main checkout: the dev stops and the wave hands the task back to the lead
        return f"The job worktree could not be created: {str(e)[:400]}. Edit NOTHING. Reply at once with VERDICT: BLOCKED and that reason."
    if info:
        maincheck.snapshot(getattr(a, "dir", "."), a.stage, task["id"])  # a dev that writes to the main checkout is named after its run
        linkguard.snapshot(getattr(a, "dir", "."), a.stage, task["id"])  # the dev starts now: what its linked repos hold is not its doing
    if not info:
        return (
            f"Work in place on `{work_branch(project(getattr(a, 'dir', '.')), getattr(a, 'feature', None) or getattr(a, 'stage', ''))}` (no job branch) "
            f"unless the task names a branch. Commit early: when a part of the task passes its Test line, commit it at once, so a session cut by time "
            f"keeps its work; never commit a part whose tests are red. Stage your files, then commit with "
            f'`{tool_cmd("commit.py")} --subject "<type>(<area>): <what>"`.'
        )
    paths = "; ".join(f"`{p}`" + ("" if r == next(iter(info["repos"])) else f" (repo {r})") for r, p in info["repos"].items())
    first = next(iter(info["repos"].values()))
    ws = os.path.abspath(getattr(a, "dir", "."))
    return (
        f"Work ONLY in these job worktrees, already created on branch `{info['branch']}`: {paths}. Run every command from `{first}` (your current directory; "
        f"paths in the task are relative to it; a repo listed after it sits inside it at its relative path). "
        f"Commit early: when a part of the task passes its Test line, commit it at once, so a session cut by time keeps its work. One command commits in "
        f"every worktree you changed, nested repos too: "
        f'`{tool_cmd("wt.py")} commit --stage {a.stage} --task {task["id"]} --subject "<type>(<area>): <what>" --dir {ws}` '
        f"(type feat|fix|test|docs|refactor|chore; one line). Do not run `git commit` yourself. Do not merge, do not remove worktrees. "
        f"A nested repo not listed above is a read-only link: never edit through it; if the task needs to change one, first run "
        f"`{tool_cmd('wt.py')} add-repo --stage {a.stage} --task {task['id']} --repo <nested repo path> --dir {ws}`. "
        f"{REPORT_PLACE_NOTE.format(folder=os.path.join(ws, WORK_DIR, a.stage, REPORTS_DIR), worktrees=WT_DIR)}"
    )


def _lint_left(a, task):
    """One line for the reviewer brief: findings the quality run still reports on the changed lines (the dev may have skipped some). Count only; the
    reviewer neither lists nor judges them. Any error or a clean run -> ''."""
    if not qualityrun_on(a):
        return ""
    try:
        if TOOLS not in sys.path:
            sys.path.insert(0, TOOLS)
        from audit import qualityrun

        v, text = qualityrun.run(a.stage, task["id"], os.path.abspath(getattr(a, "dir", ".")))
    except Exception as ex:  # noqa: BLE001  # KEEP: advisory lint line only; swallowed() logs it and a review is never blocked by it
        swallowed("steps.lint_line", ex)
        return ""
    n = sum(int(m) for m in re.findall(r"(\d+) finding\(s\)", text)) if v == "FAIL" else 0
    return (
        f". Driver lint left: {n} finding(s) on the changed lines (script quality run; count only, do not list or judge them, state the count in your reply)"
        if n
        else ""
    )


def docs_only(diff) -> bool:
    """True when every file in the diff matches a GATE_SKIP_PATHS glob (docs only). False for an empty or unparsed diff."""
    names = re.findall(r"(?m)^diff --git a/(\S+) b/", diff or "")
    return bool(names) and only_docs(names)


def gate_output(a, task) -> str:
    """Tail of the report of the task's last driver test run ("" when none ran or the file is gone): the reviewer reads it in the brief instead of rerunning the
    gate."""
    evs = [e for e in (getattr(a, "orch_events", None) or []) if e.get("task") == task["id"]]
    ids = script_ids(evs, CAUSE_TEST_RUN)
    rep = next((e for e in reversed(evs) if e["ev"] == EV_REPORT and e.get("id") in ids and e.get("file")), None)
    return "\n".join(filter(None, [read_text(rep["file"]).strip()[-GATE_OUTPUT_CHARS:] if rep else "", *task_join_notes(a, task["id"])]))


def _unrun_without_step(a, task) -> str:
    """-> the not-run line of the changed test files of a project with no test run step and no test command: no script looked at them; '' for any other."""
    info = job_info(a, task["id"], create=False)
    if not info or testrun_on(a) or project(getattr(a, "dir", "."))[AFFECTED_TEST_CMD_KEY]:
        return ""
    paths = (gitx.try_out(info["root"], "diff", "--name-only", f"{info['base']}...HEAD") or "").splitlines()
    files, skipped = test_files(info["root"], paths)
    return not_run_line({**dict.fromkeys(files, NO_COMMAND), **skipped})


def unrun_tests_note(a, task) -> str:
    """Reviewer brief sentence with the test files the task's last test run (its UNRUN_FILE_NAME file) and last related-tests check (its report) did not
    run, in full; '' when there are none."""
    evs = [e for e in (getattr(a, "orch_events", None) or []) if e.get("task") == task["id"]]
    ids = script_ids(evs, CAUSE_RELATED_TESTS)
    rep = next((e for e in reversed(evs) if e["ev"] == EV_REPORT and e.get("id") in ids and e.get("file")), None)
    unrun = os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage, UNRUN_FILE_NAME.format(task=task["id"]))
    lines = [read_text(unrun), *(read_text(rep["file"]).splitlines() if rep else []), _unrun_without_step(a, task)]
    lines = [ln for ln in dict.fromkeys(lines) if ln.startswith(NOT_RUN_PREFIX)]
    return NOT_RUN_REVIEW_NOTE.format(lines=" ".join(lines)) if lines else ""


def claims_note(a, task, task_file) -> str:
    """Reviewer brief sentences with the claim map and the removed names left in use, from the task's dev reports; '' for what they do not hold."""
    evs = history(getattr(a, "orch_events", None) or [], task["id"])
    texts = [read_text(f) for f in earlier_dev_reports(evs, "")]
    return claim_map.review_note(read_text(task_file), claim_map.merged(texts)) + fallout.review_note(claim_map.merged(texts[-1:], STILL_USED_KEY))


def _test_form(root, text) -> str:
    """-> the reviewer brief text with the one form its guard takes for a test run of its own (a mutation check), on the first plain Test line of the task
    TEXT; '' when the task has none or ROOT, the job worktree, is not known."""
    plain = (strip_qrun_prefix(line) for line in field(text, "Test") if len(split_commands(line)) == 1)
    first = next(plain, "")
    return f". A test you run yourself (a mutation check), alone in its call: `cd {shlex.quote(root)} && {QRUN_WRAPPER} -- {first}`" if first and root else ""


def _review_base(a, task, change=""):
    """The reviewer brief text on where the result is and what ran. CHANGE: the diff a later round reads in place of the whole one."""
    info = job_info(a, task["id"], create=False)
    if not info:
        return "`git diff -p <base>`, base = the commit before this stage's first task"
    d = job_diff(a, task["id"])
    head = (
        f"the work is committed on branch `{info['branch']}` (worktrees: {', '.join(info['repos'].values())}); full diff per repo: `git diff -p "
        f"{info['base']}...{info['branch']}`; leave the worktrees as they are{_test_form(info.get('root', ''), read_text(_task_file(a, task)))}"
    )
    ran = (
        ". Driver test run: the script already ran the task's Test lines in the worktree after the dev's last DONE and they passed (a task with no Test "
        "line was not run); do not rerun them or the gate"
        if testrun_on(a)
        else ""
    )
    out = gate_output(a, task) if testrun_on(a) else ""
    green = f". Green gate output (tail, from the driver run; the gate passed):\n{out}\n" if out else ""
    docs = f". Docs-only diff: review in at most {REVIEW_DOCS_MAX_TURNS} turns" if docs_only(d) else ""
    return (
        head
        + ran
        + _lint_left(a, task)
        + green
        + docs
        + (change or (f". The change as the script saw it (long diffs are cut, read the rest with the command above):\n{d}\n" if d else ""))
    )


def dev_notes(task_file, rework_file) -> str:
    """Dev brief notes that depend on the task text: the claims to answer, lizard (task or rework),
    ci_drift_ignore and public-words (task only); the docs-edit line only when the stage has no docs task and the task names no doc itself."""
    names_doc = bool(docs_written(read_text(task_file)))
    return (
        claim_map.dev_note(read_text(task_file))
        + ("" if stage_has_docs_task(task_file) or names_doc else DOCS_EDIT_NOTE)
        + (LIZARD_NOTE if mentions([task_file, rework_file], ("lizard", "AUDIT.md")) else "")
        + (CI_DRIFT_NOTE if mentions([task_file], ("ci_drift_ignore", "ci.only")) else "")
        + (PUBLIC_WORDS_NOTE if mentions([task_file], ("public-words", "public words")) else "")
    )


def _task_file(a, task) -> str:
    return os.path.join(os.path.abspath(getattr(a, "dir", ".")), WORK_DIR, a.stage, f"{task['id']}.md")


def shared_text(a, task, role) -> str:
    """-> the part of a dev or reviewer brief that the session gets as system text (claude.with_system), beside its prompt: a prompt cache reuses a system text
    that an earlier session sent word for word, never the start of a longer prompt. So nothing here names a stage, a task, a session or a job folder.
    A dev's text also holds the guidelines: it is the same for the tasks of a project whose predicted paths are of the same languages."""
    fields = f" {REPORT_FIELDS_HEAD} {STATUS_KEYS_TEXT}"
    if role != DEV:
        return f"{SHARED_MARK}{BASH_NOTE}{REVIEW_PRODUCER_NOTE}{fields}"
    return (
        SHARED_MARK
        + " mark nothing yourself."
        + BASH_NOTE
        + NO_CHECKOUT_NOTE
        + HEADLESS_GREP_NOTE
        + gates_note(a)
        + dev_gate_note(a)
        + dev_format_note(a)
        + db_start_note(a)
        + FALLOUT_DEV_NOTE
        + HANDOFF_DEV_NOTE
        + fields
        + guidelines_note(_task_file(a, task), os.path.abspath(getattr(a, "dir", ".")))
    )


def _dev_prompt(a, task, rework_file, t, ws) -> str:
    evs = getattr(a, "orch_events", None) or []
    rework = rework_note(rework_file, main_dirt_report(rework_file))
    red = bool(re.match(RED_BRIEF_RE, os.path.basename(rework_file or "")))  # what is red leads the brief: the task text below is known work
    return (
        f"Stage {a.stage}, {task['id']}: do the task whose whole text stands below. {_where(a, task)}"
        + (rework if red else "")
        + pattern_header_note(ws, t)
        + complexity_note(t)
        + dev_notes(t, rework_file)
        + affected_note(t, AFFECTED_DEV, ws)
        + lead_note(t)
        + dev_report_prose_note(read_text(t))
        + handoff.depends_note(ws, a.stage, task["id"], evs)
        + ("" if rework_file else code_map(ws, read_text(t)))  # a rework has commits of its own: the line numbers of the stage's tree are off
        + READ_FILES_NOTE
        + task_part(t)
        + entry_split.entry_note(ws, a.stage, task["id"], DEV)
        + fix_cover.findings_note(ws, a.stage, task["id"])
        + ("" if red else rework)
    )


def _review_prompt(a, task, t, ws) -> str:
    evs = getattr(a, "orch_events", None) or []
    before = review_rounds.before(a, task["id"])
    return (
        f"Stage {a.stage}, {task['id']}: review the result of the task whose whole text stands below against its done criteria."
        + guidelines_pointer(t, ws)
        + affected_note(t, AFFECTED_REVIEW)
        + scope_review_note(a, task["id"])
        + claims_note(a, task, t)
        + done_proof_note(t)
        + review_report_prose_note(read_text(t))
        + review_note(a, task["id"])
        + unrun_tests_note(a, task)
        + handoff.review_note(task["id"], evs)
        + task_part(t)
        + entry_split.entry_note(ws, a.stage, task["id"], REVIEWER)
        + fix_cover.findings_note(ws, a.stage, task["id"])
        + review_rounds.asked_note(before)
        + f"The result: {_review_base(a, task, review_rounds.change_note(before))}."
    )


def prompt_for(a, task, role, rework_file, rid) -> str:
    """-> the prompt of a dev or a reviewer, the task's own part of its brief (shared_text is the other): the notes on this task, for a first dev session the
    code map, the task text, then what this round adds and how to report."""
    ws = os.path.abspath(getattr(a, "dir", "."))
    t = _task_file(a, task)
    body = _dev_prompt(a, task, rework_file, t, ws) if role == DEV else _review_prompt(a, task, t, ws)
    return body + tail(a, rid, "|".join(ROLES[role][0]), keys="", own_scripts=True)


def plan_fix_prompt(a, task, rid, why, report) -> str:
    """Architect brief for a plan fault that the report REPORT of a reviewer or a dev names: correct the task file, never the code."""
    t = os.path.join(os.path.abspath(getattr(a, "dir", ".")), WORK_DIR, a.stage, f"{task['id']}.md")
    return (
        f"Stage {a.stage}: a plan error was found in the task file {t} (the dev's code is not at fault): {why} Report: {report}. "
        f"Edit ONLY that task file so its paths, names and Done/Test lines match the code the diff's routes "
        f"and callers actually use, and each Test line runs and selects tests. "
        f"Add each new path the task makes to its Predicted paths; touch no other task, no {TASKS_FILE} row, no code. "
        "If the report shows no plan error, change nothing and reply BLOCKED."
        + tail(a, rid, "|".join(ROLES["architect"][0][:2]), "a 3-line summary of the change to the task file", own_scripts=True)
    )


def testrun_on(a) -> bool:
    return bool(project(getattr(a, "dir", ".")).get("testrun", True))


def qualityrun_on(a) -> bool:
    return bool(project(getattr(a, "dir", ".")).get("qualityrun", True))
