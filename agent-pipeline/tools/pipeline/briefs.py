"""Task briefs: the dev and reviewer prompts, code leads and the script-driven switches they read."""

import fnmatch
import os
import re
import sys
from pathlib import Path

from . import entry_cards, gitx, linkguard, maincheck
from .briefs_leads import (  # re-exported: the names moved out of this module
    LEAD_RE as LEAD_RE,
)
from .briefs_leads import (
    PATTERN_RE as PATTERN_RE,
)
from .briefs_leads import (
    drop_stale_leads as drop_stale_leads,
)
from .briefs_leads import (
    extra_leads as extra_leads,
)
from .briefs_leads import (
    fit_block as fit_block,
)
from .briefs_leads import (
    lead_body as lead_body,
)
from .briefs_leads import (
    lead_lines as lead_lines,
)
from .briefs_leads import (
    lead_slices as lead_slices,
)
from .briefs_leads import (
    leads_for as leads_for,
)
from .briefs_leads import (
    led_files as led_files,
)
from .briefs_leads import (
    related_files as related_files,
)
from .briefs_leads import (
    search_leads as search_leads,
)
from .briefs_leads import (
    slice_chars as slice_chars,
)
from .briefs_leads import (
    unique_leads as unique_leads,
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
    DEV_CITE_NOTE as DEV_CITE_NOTE,
)
from .briefs_notes import (
    DEV_FORMAT_NOTE as DEV_FORMAT_NOTE,
)
from .briefs_notes import (
    DEV_FULL_GATE_NOTE as DEV_FULL_GATE_NOTE,
)
from .briefs_notes import (
    DEV_TIMEOUT_NOTE as DEV_TIMEOUT_NOTE,
)
from .briefs_notes import (
    DEVTOOLS_NOTE as DEVTOOLS_NOTE,
)
from .briefs_notes import (
    DOCS_EDIT_NOTE as DOCS_EDIT_NOTE,
)
from .briefs_notes import (
    DOCS_OWNER_NOTE as DOCS_OWNER_NOTE,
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
    MUTATION_NOTE as MUTATION_NOTE,
)
from .briefs_notes import (
    NOT_RUN_REVIEW_NOTE as NOT_RUN_REVIEW_NOTE,
)
from .briefs_notes import (
    PUBLIC_WORDS_NOTE as PUBLIC_WORDS_NOTE,
)
from .briefs_notes import (
    REVIEW_PRODUCER_NOTE,
    done_proof_note,
    scope_review_note,
)
from .briefs_notes import (
    TASK_GATES_NOTE as TASK_GATES_NOTE,
)
from .briefs_notes import (
    TOOL_OUTPUT_RE as TOOL_OUTPUT_RE,
)
from .briefs_notes import (
    TOOLING_BLOCKED_NOTE as TOOLING_BLOCKED_NOTE,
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
    docs_owner_note as docs_owner_note,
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
    mutation_note as mutation_note,
)
from .briefs_notes import (
    owns_docs as owns_docs,
)
from .briefs_notes import (
    pattern_header_note as pattern_header_note,
)
from .briefs_notes import (
    removed_word_note as removed_word_note,
)
from .briefs_notes import (
    rework_note as rework_note,
)
from .briefs_notes import (
    stage_has_docs_task as stage_has_docs_task,
)
from .briefs_text import (
    DEV_SCOPE_NOTE,
    NAV,
    NO_CHECKOUT_NOTE,
    REVIEW_DOC_FORCED_NOTE,
    WORKTREE_NOTE,
)
from .changed_select import test_files
from .configuration import (
    AFFECTED_TEST_CMD_KEY,
    CAUSE_RELATED_TESTS,
    CAUSE_TEST_RUN,
    EV_REPORT,
    GATE_OUTPUT_CHARS,
    GATE_SKIP_PATHS,
    HEADLESS_GREP_NOTE,
    RED_GATE_RULE,
    REVIEW_DOCS_MAX_TURNS,
    SCOPE_HINT_NOTE,
    SCRATCH_DIR,
    TASKS_FILE,
    UNRUN_FILE_NAME,
    WORK_DIR,
    project,
    tool_cmd,
    work_branch,
)
from .configuration.status_marks import STATUS_BLOCK_ASK
from .docs_join_check import task_join_notes
from .event_cause import script_ids
from .file_commands import NO_COMMAND, NOT_RUN_PREFIX, not_run_line
from .plan_report_claims import dev_report_prose_note, review_report_prose_note
from .util import TOOLS, read_text, swallowed
from .verdicts import ROLES
from .worktrees import job_diff, job_info, review_note


def tail(a, rid, allowed, what="your full report") -> str:
    return (
        f" Scratchpad for temp files and logs: {WORK_DIR}/{a.stage}/{SCRATCH_DIR}/ (write nothing temporary elsewhere; delete what you no longer need "
        f"when you finish)."
        f" Write {what} to .work/{a.stage}/reports/report-{rid}.md, its FIRST line `VERDICT: {allowed}`; {STATUS_BLOCK_ASK}. Then reply with exactly: "
        f"REPORT {rid}"
    )


def research_prompt(a, task, rid) -> str:
    """The brief of a `Type: research` task for the scout (read-only, no Write tool): the task file is the checklist; the scout's reply is the report, the lead
    saves it."""
    t = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage, f"{task['id']}.md")
    return (
        f"Stage {a.stage}: answer the research question of the task in {t} (read it there; index .work/{a.stage}/{TASKS_FILE}). Do its Goal and Steps; read "
        f"the tree only, never edit or delete."
        " Your reply is the document the task names, not a file: you have no Write tool, so the lead saves your reply as the report."
        " Cite upstream files (outside the repo) as `file.go line 87`: the word line goes between the name and the number, never a colon (`file.go:87`)."
        " The first line of your reply is `VERDICT: DONE|BLOCKED` (BLOCKED when the question cannot be answered from the tree; then say why in the body), "
        "then the document body."
        f" Finally, {STATUS_BLOCK_ASK}."
        f" Scratchpad for temp files: {WORK_DIR}/{a.stage}/{SCRATCH_DIR}/ (write nothing temporary elsewhere). Report id: {rid}."
    )


ENV_DRY_NO_CCN = "PIPELINE_DRY_NO_CCN"  # set by the dry-run walker: no job worktrees, no complexity gate (no worktrees there)


def read_head(a, name, n=600) -> str:
    try:
        return Path(os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage, name)).read_text(encoding="utf-8")[:n]
    except OSError:
        return ""


def leads(a, task) -> str:
    return leads_for(a, task["id"], read_head(a, f"{task['id']}.md", 3000))


def _where(a, task):
    """Dev brief sentence on where to work: the script-made job worktrees when `worktrees` is on in pipeline.json, else in place."""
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
            f"unless the task file names a branch; commit only after the tests pass."
        )
    paths = "; ".join(f"`{p}`" + ("" if r == next(iter(info["repos"])) else f" (repo {r})") for r, p in info["repos"].items())
    first = next(iter(info["repos"].values()))
    return (
        f"Work ONLY in these job worktrees, already created on branch `{info['branch']}`: {paths}. Never edit the main checkouts: edit files only with "
        f"paths relative to your worktree or absolute paths under it, never a path into the main checkout. Run every command from `{first}` "
        f"(paths in the task file are relative to it; a repo listed after it sits inside it at its relative path). After the tests pass, commit ALL your "
        f"work with one command (it commits in every worktree you changed, nested repos too): "
        f'`{tool_cmd("wt.py")} commit --stage {a.stage} --task {task["id"]} --subject "<type>(<area>): <what>"'
        f" --dir {os.path.abspath(getattr(a, 'dir', '.'))}` "
        f"(type feat|fix|test|docs|refactor|chore; one line). Do not run `git commit` yourself. Do not merge, do not remove worktrees. "
        f"A nested repo not listed above is a read-only link: never edit through it; if the task needs to change one, first run "
        f"`{tool_cmd('wt.py')} add-repo --stage {a.stage} --task {task['id']} --repo <nested repo path> --dir {os.path.abspath(getattr(a, 'dir', '.'))}`. "
        + RED_GATE_RULE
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
    return bool(names) and all(any(fnmatch.fnmatch(n, g) for g in GATE_SKIP_PATHS) for n in names)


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


def _review_base(a, task):
    info = job_info(a, task["id"], create=False)
    if not info:
        return "git diff vs the stage base = the commit before this stage's first task"
    d = job_diff(a, task["id"])
    head = (
        f"the work is committed on branch `{info['branch']}` (worktrees: {', '.join(info['repos'].values())}); full diff per repo: `git diff "
        f"{info['base']}...{info['branch']}`; leave the worktrees as they are"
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
        + (f". The change as the script saw it (long diffs are cut, read the rest with the command above):\n{d}\n" if d else "")
    )


# dev brief: commit each passing part at once, so a session cut by time keeps its work
def commit_early_note(a, task) -> str:
    """Dev brief: commit each part that passes its Test line at once, so a session cut by time keeps its work."""
    return (
        " Commit early: when a part of the task passes its Test line, commit it at once with"
        f' `{tool_cmd("wt.py")} commit --stage {a.stage} --task {task["id"]} --subject "<type>(<area>): <what>"'
        f" --dir {os.path.abspath(getattr(a, 'dir', '.'))}`"
        " (type feat|fix|test|docs|refactor|chore; one line), so a session cut by time keeps its work."
    )


def dev_notes(task_file, rework_file) -> str:
    """Dev brief notes that depend on the task text: lizard (task or rework), ci_drift_ignore and public-words (task only), the mutation line (task only); the
    docs-edit line only when the stage has no docs task and the task names no doc itself."""
    names_doc = bool(docs_written(read_text(task_file)))
    return (
        ("" if stage_has_docs_task(task_file) or names_doc else DOCS_EDIT_NOTE)
        + (LIZARD_NOTE if mentions([task_file, rework_file], ("lizard", "AUDIT.md")) else "")
        + (CI_DRIFT_NOTE if mentions([task_file], ("ci_drift_ignore",)) else "")
        + (PUBLIC_WORDS_NOTE if mentions([task_file], ("public-words", "public words")) else "")
        + removed_word_note(task_file)
        + mutation_note(task_file)
    )


def prompt_for(a, task, role, rework_file, rid) -> str:
    ws = os.path.abspath(getattr(a, "dir", "."))
    t = os.path.join(ws, WORK_DIR, a.stage, f"{task['id']}.md")
    out = (
        NAV
        + leads(a, task)
        + tail(
            a, rid, "|".join(ROLES[role][0]), "your full report (files changed, test result, any ESCALATE line; for a review: counts and every 'wrong' item)"
        )
    )
    if role == "dev":
        extra = (
            rework_note(rework_file, main_dirt_report(rework_file))
            + NO_CHECKOUT_NOTE
            + DEV_SCOPE_NOTE
            + commit_early_note(a, task)
            + HEADLESS_GREP_NOTE
            + WORKTREE_NOTE
            + pattern_header_note(os.path.abspath(getattr(a, "dir", ".")), t)
            + gates_note(a)
            + dev_gate_note(a)
            + dev_format_note(a)
            + db_start_note(a)
            + TOOLING_BLOCKED_NOTE
            + complexity_note(t)
            + DEV_CITE_NOTE
            + docs_owner_note(t)
            + dev_notes(t, rework_file)
            + affected_note(t, AFFECTED_DEV)
            + lead_note(t)
            + guidelines_note(t, ws)
            + dev_report_prose_note(read_text(t))
            + (done_proof_note(t) if rework_file else "")
        )
        return (
            f"Stage {a.stage}: take the task in {t} (read it there, not in the worktree; index .work/{a.stage}/{TASKS_FILE}).{extra} Mark nothing yourself. "
            f"{_where(a, task)}{entry_cards.task_note(ws, a.stage, task['id'], entry_cards.DEV_USE)}{out}"
        )
    return (
        f"Review the result of the task in {t} against its done criteria ({_review_base(a, task)}). Before a FAIL on a 'still present' claim, quote the "
        f"exact line from the current file.{docs_owner_note(t)}{affected_note(t, AFFECTED_REVIEW)}"
        f"{guidelines_note(t, ws)}{SCOPE_HINT_NOTE}{REVIEW_DOC_FORCED_NOTE}{REVIEW_PRODUCER_NOTE}{scope_review_note(a, task['id'])}"
        f"{done_proof_note(t)}{review_report_prose_note(read_text(t))}{review_note(a, task['id'])}{unrun_tests_note(a, task)}"
        f"{entry_cards.task_note(ws, a.stage, task['id'], entry_cards.REVIEW_USE)}{out}"
    )


def plan_fix_prompt(a, task, rid, why, report) -> str:
    """Architect brief for a reviewer PLAN-ERROR: correct the task file, never the code."""
    t = os.path.join(os.path.abspath(getattr(a, "dir", ".")), WORK_DIR, a.stage, f"{task['id']}.md")
    return (
        f"Stage {a.stage}: the reviewer found a plan error in the task file {t} (the dev's code is not at fault): {why} Review report: {report}. "
        f"Edit ONLY that task file so its Done/Test lines match the code the diff's routes and callers actually use; touch no other task, no {TASKS_FILE} row, "
        "no code. "
        "If the report shows no plan error, change nothing and reply BLOCKED."
        + tail(a, rid, "|".join(ROLES["architect"][0][:2]), "a 3-line summary of the change to the task file")
    )


def testrun_on(a) -> bool:
    return bool(project(getattr(a, "dir", ".")).get("testrun", True))


def qualityrun_on(a) -> bool:
    return bool(project(getattr(a, "dir", ".")).get("qualityrun", True))
