"""Acceptance step: run the `- cmd:` lines of the Plan.md `## Acceptance checklist` from a fresh worktree of the stage branch (plus a worktree of each nested repo that has that branch), no model. Prebuilt artifacts named by pipeline.json `seed_build` are copied in, like for a job worktree (a fresh checkout has no target/). pipeline.json `acceptance_prep` (list of commands, e.g. a build) runs first in the worktree, listed like any command; a failing prep fails the step.

The worktree is removed in a finally; the stage branch and the main checkout stay untouched. `- eyes:` lines are not run: they are copied
into acceptance.md as MANUAL and listed in the output for the lead."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable

from . import acceptance_skips, gitx, pr_body, retry_note, worktree, worktree_base, worktree_setup
from .acceptance_rows import count_row_items
from .configuration import (
    ACCEPTANCE_CMD_TAG,
    ACCEPTANCE_EYES_TAG,
    ACCEPTANCE_FILE,
    ACCEPTANCE_MANUAL,
    ACCEPTANCE_NONE_TAG,
    ACCEPTANCE_REVIEW_AGENT,
    ACCEPTANCE_REVIEW_FILE,
    ACCEPTANCE_STEP,
    ACCEPTANCE_TAIL_LINES,
    ACCEPTANCE_TIMING_FLAG_KEY,
    ACCEPTANCE_TIMINGS_LOG,
    ACCEPTANCE_TMP_PREFIX,
    AGENT_CAP_NAME,
    BLOCKED,
    DONE,
    ENV_ACCEPT_ROOT,
    ENV_DRIVER_RUN,
    ENV_SCRIPT_TIMEOUT,
    FAIL,
    GATE_TIMEOUT_S,
    GIT_LONG_TIMEOUT_S,
    ORCH_LOG,
    PASS_WITH_MANUAL,
    PLAN_FILE,
    PR_BODY_FILE,
    QRUN_PG_FLAG,
    QRUN_PREFIX,
    REPORTS_DIR,
    TESTCMD_HINT_KEY,
    TOOLS_DIR,
    WORK_DIR,
    limit_text,
    project,
    repo_dir,
    setting_key,
    tool_setting,
    work_branch,
)
from .plan_files import BULLET_PREFIX, PlanError, acceptance_items, checklist_items, none_line_reason
from .slow_suite import REASON, is_timeout, record
from .util import read_jsonl, read_text, strip_qrun_prefix, write_text

LIMIT_SETTING = "ACCEPTANCE_TIMEOUT_S"  # the tool setting that limits one acceptance command
QRUN = os.path.join(TOOLS_DIR, "qrun.py")
EXTRA_S = 60  # backstop over the per-command limit that qrun enforces itself


def _qrun_argv(cmd) -> tuple[list[str], str]:
    """(qrun flags, shell command) of one check line: a `cs-qrun --postgres -- ` prefix gives the flag, as the gate's qrun call does."""
    stripped = cmd.lstrip()
    pg_prefix = QRUN_PREFIX.replace(" -- ", f" {QRUN_PG_FLAG} -- ", 1)
    if stripped.startswith(pg_prefix):
        return [QRUN_PG_FLAG], stripped[len(pg_prefix) :]
    return [], strip_qrun_prefix(cmd)


def qrun_runner(cmd, cwd, timeout) -> tuple[int, str]:
    """-> (exit code, output) of one shell command run through qrun in CWD (the acceptance worktree, which qrun's test_env root follows)."""
    env = {**os.environ, ENV_SCRIPT_TIMEOUT: str(timeout), ENV_ACCEPT_ROOT: cwd}
    flags, body = _qrun_argv(cmd)
    try:
        r = subprocess.run(
            [sys.executable, "-I", QRUN, *flags, "--", "sh", "-c", body],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout + EXTRA_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, f"cannot run: {e}"
    return r.returncode, (r.stdout + r.stderr).strip()


PASS, UNKNOWN = "PASS", "UNKNOWN"  # verdicts of a MANUAL item (FAIL is imported from configuration); UNKNOWN: a human judgement, listed for the lead
MISSING = "MISSING"  # verdict of a MANUAL item the reviewer reply has no line for: it blocks
_MANUAL_VERDICT_RE = re.compile(r"^\s*(?:[-*]\s*)?MANUAL (\d+):\s*(PASS|FAIL|UNKNOWN)\b", re.MULTILINE)
_QRUN_LOG_RE = re.compile(r"^(?:FAIL|OK|SKIPPED)[^\n(]*\(log: ([^)\n]+)\)", re.MULTILINE)  # qrun summary line naming its full log


def manual_review_brief(manual, branch, base, docs, missing=None, note="", body_file="") -> str:
    """-> reviewer brief for the `eyes:` texts MANUAL: check each against the diff `base...branch` and the DOCS, one `MANUAL n: PASS|FAIL|UNKNOWN` line per item.
    MISSING: the item numbers (1-based) a reply left out; the brief then asks for those items only and keeps their numbers. None = all items.
    NOTE: the lead's retry note of the acceptance step, read first; "" = none.
    BODY_FILE: the file holding the full PR body of the stage; the brief names it as the only source of that body. "" = no body file."""
    refs = ", ".join(f"`{d}`" for d in docs) or "none listed"
    picked = [(n, text) for n, text in enumerate(manual, 1) if missing is None or n in missing]
    items = "\n".join(f"{n}. {text}" for n, text in picked)
    lead = "" if missing is None else "Your earlier reply left these items out; answer only these items, with the same numbers.\n"
    retry = f"Retry note from the lead (read first): {note}\n" if note else ""
    body = (
        f"The PR body of this stage is the whole of `{body_file}`: read that file for it, never `gh pr view` or a terminal view, which cuts a long body.\n"
        if body_file
        else ""
    )
    return (
        f"{retry}Check each manual item below against the code. Read the diff: `git diff {base}...{branch}`. Read these docs: {refs}. "
        "You cannot run the app: judge from the code, with file:line evidence.\n"
        "Answer with exactly one line per item, in this form and no other: `MANUAL n: PASS|FAIL|UNKNOWN - <evidence>`. "
        "PASS = the code shows the item holds; FAIL = it does not. "
        "UNKNOWN = a human judgement the diff and docs cannot settle (UNKNOWN does not fail the step; the lead decides): give it only when the item needs a person's eyes, never as a guess. "
        "A missing line counts as MISSING and blocks. "
        "A re-find of a DOM node the app redraws, which the task requires, is not a test retry "
        "and does not fail a no-retry item; re-running a failed test or assertion is still a retry.\n"
        f"{body}{lead}Items:\n{items}\n"
    )


def _verdict_lines(reply) -> dict[int, str]:
    """-> {item number: verdict} of the reviewer REPLY (`MANUAL i: PASS|FAIL|UNKNOWN`); the first line per item wins."""
    found: dict[int, str] = {}
    for m in _MANUAL_VERDICT_RE.finditer(reply):
        found.setdefault(int(m.group(1)), m.group(2))
    return found


def manual_verdicts(reply, n) -> list[str]:
    """-> the n verdicts of the reviewer REPLY (`MANUAL i: PASS|FAIL|UNKNOWN`, first line per item wins); an item with no line is MISSING."""
    found = _verdict_lines(reply)
    return [found.get(i, MISSING) for i in range(1, n + 1)]


def pr_body_file(workspace, stage) -> str:
    """-> the file of the full stage PR body the acceptance reviewer reads; in the stage reports folder."""
    return os.path.join(workspace, WORK_DIR, stage, REPORTS_DIR, PR_BODY_FILE)


def review_file(workspace, stage) -> str:
    """-> the file the acceptance reviewer writes its verdict lines to; in the stage reports folder, where review_guard lets a reviewer write."""
    return os.path.join(workspace, WORK_DIR, stage, REPORTS_DIR, ACCEPTANCE_REVIEW_FILE)


def claude_reviewer(workspace, stage) -> Callable[[str], str]:
    """-> reviewer(brief) -> reply text: runs the reviewer agent in WORKSPACE; it writes its verdict lines to review_file, which is the reply."""
    from . import claude
    from . import session as session_mod

    path = review_file(workspace, stage)

    def reviewer(brief) -> str:
        write_text(path, "")
        prompt = f"{brief}\nWrite the answer lines to `{os.path.relpath(path, workspace)}`."
        session_mod.session(claude.claude_args(ACCEPTANCE_REVIEW_AGENT, None, None, prompt, workspace), workspace, None)
        return read_text(path)

    return reviewer


def _line(status, rc, cmd, text):
    tail = " | ".join(x.strip() for x in text.splitlines()[-ACCEPTANCE_TAIL_LINES:] if x.strip())
    return f"- {status} exit {rc}: `{cmd}`" + (f" -> {tail}" if tail else "")


def _keep_failed_log(out, dest, n):
    """Copy the qrun log that the failed command's output OUT names into DEST (the stage reports folder) as failure N, before the temp checkout is dropped. No log named: DEST gets OUT itself."""
    os.makedirs(dest, exist_ok=True)
    m = _QRUN_LOG_RE.search(out)
    if m and os.path.isfile(m.group(1)):
        shutil.copyfile(m.group(1), os.path.join(dest, f"acceptance-{n}-{os.path.basename(m.group(1))}"))
    else:
        write_text(os.path.join(dest, f"acceptance-{n}.log"), out + "\n")


def _timed_cmd(text, hint, flag) -> str:
    """-> the command to run: TEXT with FLAG appended when TEXT starts with the project test command HINT; otherwise TEXT unchanged (an unset HINT or FLAG changes nothing)."""
    if hint and flag and text.startswith(hint):
        return f"{text} {flag}"
    return text


def _keep_timing_log(out, dest, n):
    """Write the full output of a flagged (timed) acceptance command into DEST (the stage reports folder) as timings log N, before the temp checkout is dropped; pass or fail."""
    write_text(os.path.join(dest, ACCEPTANCE_TIMINGS_LOG.format(n=n)), out + "\n")


def checklist_lines(text) -> list[str]:
    """The non-blank lines of an acceptance file; only `- cmd:` and `- eyes:` lines are accepted, any other line refuses the whole file."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise PlanError("acceptance file has no `- cmd:` or `- eyes:` line, plan unchanged")
    if any(none_line_reason(ln) is not None for ln in lines):
        if len(lines) != 1 or not none_line_reason(lines[0]):
            raise PlanError("acceptance `- none:` line must be the only line and give a reason (`- none: <reason>`), plan unchanged")
        return lines
    tags = (f"{BULLET_PREFIX}{ACCEPTANCE_CMD_TAG}", f"{BULLET_PREFIX}{ACCEPTANCE_EYES_TAG}")
    refused = [ln for ln in lines if not ln.startswith(tags)]
    if refused:
        raise PlanError("acceptance refuses these lines (only `- cmd:` and `- eyes:` lines allowed), plan unchanged: " + " | ".join(refused))
    return lines


def _run_items(plan_md_text) -> list[tuple[str, str]]:
    """-> [(tag, text)] to run: the cmd and eyes lines; a checklist of one `- none: <reason>` line gives one (none tag, reason) item, which run_items never executes."""
    lines = checklist_items(plan_md_text)
    if len(lines) == 1 and (reason := none_line_reason(lines[0])) is not None:
        return [(ACCEPTANCE_NONE_TAG, reason)]
    return [i for i in acceptance_items(plan_md_text) if i[0]]


def run_items(items, cwd, runner, timeout, keep=None, hint=None, flag=None, keep_all=None) -> tuple[list[str], int, list[float]]:
    """-> (lines, failed count, seconds of each timed-out command) for the checklist ITEMS [(tag, text)], run in CWD with RUNNER(cmd, cwd, timeout) -> (rc, text).
    KEEP(n, text), when given, gets the output of each failed command (n = 1, 2, ...) before the caller drops CWD.
    A command that starts with HINT runs with FLAG appended; KEEP_ALL(n, text), when given, gets the output of each such command, pass or fail (n = 1, 2, ...).
    A command that hits its time limit (slow_suite.is_timeout) is not a failed command: its line says REASON and its seconds go to the list; the other commands still run.
    The lines show the command as written, never the flagged one."""
    lines, bad, timed, slow = [], 0, 0, []
    for tag, text in items:
        if tag == ACCEPTANCE_NONE_TAG:  # an empty checklist: nothing runs, the reason is the note
            lines.append(f"- {ACCEPTANCE_NONE_TAG} no checklist, reason: {text}")
        elif tag == ACCEPTANCE_EYES_TAG:
            lines.append(f"- {ACCEPTANCE_MANUAL}: {text}")
        elif tag == ACCEPTANCE_CMD_TAG:
            cmd = _timed_cmd(text, hint, flag)
            started = time.monotonic()
            rc, out = runner(cmd, cwd, timeout)
            seconds = time.monotonic() - started
            if cmd != text:
                timed += 1
                if keep_all:
                    keep_all(timed, out)
            if is_timeout(rc, out):
                slow.append(seconds)
                lines.append(_line(REASON, rc, text, out))
                continue
            bad += rc != 0
            if rc and keep:
                keep(bad, out)
            lines.append(_line(FAIL if rc else "PASS", rc, text, out))
    return lines, bad, slow


def _add_worktree(repo, branch):
    path = tempfile.mkdtemp(prefix=ACCEPTANCE_TMP_PREFIX)
    try:
        gitx.out(repo, "worktree", "add", "--detach", path, branch, timeout=GIT_LONG_TIMEOUT_S)
    except RuntimeError:
        shutil.rmtree(path, ignore_errors=True)
        raise
    return path


def _add_nested(repo, branch, path, nested):
    """Worktree of each nested repo (a private course, ignored by the outer repo) that has `branch`, at the same relative path.
    NESTED = nested_repos(repo). -> list of (nested repo, worktree path). A nested repo without the branch is left absent, as in a clean checkout."""
    added = []
    for rel in nested:
        sub = os.path.join(repo, rel)
        if not gitx.try_out(sub, "rev-parse", "--verify", "--quiet", branch):
            continue
        dest = os.path.join(path, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        gitx.out(sub, "worktree", "add", "--detach", dest, branch, timeout=GIT_LONG_TIMEOUT_S)
        added.append((sub, dest))
    return added


def _drop_worktree(repo, path, nested=()):
    for sub, dest in nested:
        gitx.try_out(sub, "worktree", "remove", "--force", dest, timeout=GIT_LONG_TIMEOUT_S)
        gitx.try_out(sub, "worktree", "prune")
    gitx.try_out(repo, "worktree", "remove", "--force", path, timeout=GIT_LONG_TIMEOUT_S)
    shutil.rmtree(path, ignore_errors=True)
    gitx.try_out(repo, "worktree", "prune")


def _populate(repo, branch, wt, cfg):
    """-> nested worktrees added under WT: the seed build, the nested repos and the private links of the checkout. Same steps as before the split."""
    worktree_setup.seed_build_files(repo, wt, cfg.get("seed_build") or [])
    names = worktree_base.nested_repos(repo)
    nested = _add_nested(repo, branch, wt, names)
    worktree.link_private(repo, wt, cfg.get("nested_repo_dir_prefix") or "", {os.path.relpath(dest, wt) for _sub, dest in nested}, names)
    return nested


def _review_verdicts(manual_items, branch, cfg, reviewer, note="", body_file="") -> list[str]:
    """-> one verdict per MANUAL item of MANUAL_ITEMS from the REVIEWER reply; a reply with no line for an item is asked again for those items."""
    base, docs = cfg["branch_release"], cfg.get("manual_review_docs") or []
    reply = reviewer(manual_review_brief(manual_items, branch, base, docs, note=note, body_file=body_file))
    for _ in range(cfg["manual_review_retries"]):  # a reply with no line for an item: ask for those items again, then keep both replies
        missing = [i for i in range(1, len(manual_items) + 1) if i not in _verdict_lines(reply)]
        if not missing:
            break
        reply += "\n" + reviewer(manual_review_brief(manual_items, branch, base, docs, missing, note=note, body_file=body_file))
    return manual_verdicts(reply, len(manual_items))


def _apply_review(lines, items, branch, cfg, reviewer, note="", scripted=None, body_file=""):
    """-> (lines, blocking, human): SCRIPTED ({item index: (verdict, text)}, from acceptance_rows) decides its MANUAL items without the reviewer; with a REVIEWER the other MANUAL items get the reviewer verdicts. The MANUAL lines take those verdicts. blocking counts the items that are FAIL or MISSING; human counts the UNKNOWN items, which the lead judges and which never fail the step."""
    manual_items = [text for tag, text in items if tag == ACCEPTANCE_EYES_TAG]
    decided = _decided(manual_items, scripted or {}, branch, cfg, reviewer, note, body_file)
    if all(v is None for v, _ in decided):
        return lines, 0, 0
    lines = _manual_lines(lines, decided)
    verdicts = [v for v, _ in decided if v is not None]
    blocking = sum(v not in (PASS, UNKNOWN) for v in verdicts)
    return lines, blocking, verdicts.count(UNKNOWN)


def _decided(manual_items, scripted, branch, cfg, reviewer, note, body_file="") -> list:
    """-> [(verdict or None, text)] per MANUAL item: a SCRIPTED item keeps the script decision; the other items take the reviewer verdicts in order (None without a REVIEWER)."""
    asked = [text for i, text in enumerate(manual_items) if i not in scripted]
    judged = iter(_review_verdicts(asked, branch, cfg, reviewer, note, body_file) if reviewer and asked else [])
    return [scripted[i] if i in scripted else (next(judged, None), text) for i, text in enumerate(manual_items)]


def _manual_lines(lines, decided) -> list:
    """-> LINES with each MANUAL line replaced by _manual_line of its item in DECIDED, in order."""
    numbered = iter(enumerate(decided, 1))
    return [_manual_line(*next(numbered)) if ln.startswith(f"- {ACCEPTANCE_MANUAL}:") else ln for ln in lines]


def _manual_line(n, decision) -> str:
    """-> the MANUAL line of item N with DECISION (verdict, text); no verdict keeps the item for the lead."""
    verdict, text = decision
    return f"- {ACCEPTANCE_MANUAL} {n}: {verdict}: {text}" if verdict else f"- {ACCEPTANCE_MANUAL}: {text}"


def _write_pr_body(workspace, stage, reviewer) -> str:
    """-> the PR body file the reviewer reads, written before the reviewer runs; "" when no REVIEWER runs (no file is written)."""
    if reviewer is None:
        return ""
    path = pr_body_file(workspace, stage)
    write_text(path, pr_body.build(workspace, stage) + "\n")
    return path


def _limit(workspace) -> tuple[float, str, str]:
    """-> (seconds one command may run, the tool_settings key that sets them, the words of a time-out text): the ACCEPTANCE_TIMEOUT_S tool setting.
    Outside a driver run qrun stops a command at GATE_TIMEOUT_S, so a longer setting is that cap here, and the key is ""."""
    seconds = tool_setting(LIMIT_SETTING, workspace)
    if ENV_DRIVER_RUN not in os.environ and seconds > GATE_TIMEOUT_S:
        return GATE_TIMEOUT_S, "", f"hit the {AGENT_CAP_NAME} ({GATE_TIMEOUT_S} s); a driver run holds `{setting_key(LIMIT_SETTING)}` = {seconds:g}"
    return seconds, setting_key(LIMIT_SETTING), limit_text(LIMIT_SETTING, seconds)


def _record_slow(workspace, stage, slow, limit):
    """One slow-suite row per timed-out command in SLOW (seconds) that hit LIMIT (_limit), under .work/<stage>/retro/."""
    stage_dir = os.path.join(workspace, WORK_DIR, stage)
    for seconds in slow:
        record(stage_dir, os.path.basename(os.path.abspath(workspace)), ACCEPTANCE_STEP, seconds, *limit[:2])


def _head(bad, not_pass, slow, limit, n_cmds, n_manual) -> str:
    """-> the first line of the step text: the failed, not-PASS or timed-out count, or all passed. N_CMDS: automatic commands; N_MANUAL: MANUAL items."""
    if bad:
        return f"{bad} of {n_cmds} commands failed"
    if not_pass:
        return f"{not_pass} of {n_manual} {ACCEPTANCE_MANUAL} item(s) not PASS"
    if slow:
        return f"{REASON}: {len(slow)} command(s) {limit[2]}"
    return "all commands passed"


def _passed_verdict(items, reviewer, human=0, scripted=()) -> str:
    """-> PASS_WITH_MANUAL when every automatic check passed and MANUAL items stay for the human (no reviewer ran, or HUMAN items the reviewer left UNKNOWN); else DONE. SCRIPTED: the MANUAL items the script decided."""
    manual_left = sum(tag == ACCEPTANCE_EYES_TAG for tag, _ in items) > len(scripted) and reviewer is None
    return PASS_WITH_MANUAL if manual_left or human else DONE


def run(workspace, stage, name, runner=qrun_runner, reviewer=None) -> tuple[str, str]:
    """-> (verdict, text). Writes .work/<stage>/acceptance.md; DONE when every cmd passed (no cmd = DONE), PASS-WITH-MANUAL when they passed and eyes: (MANUAL) items stay for the lead, else FAIL; BLOCKED when a cmd timed out and none failed (slow_suite: REASON, one slow-suite row each).
    REVIEWER(brief) -> reply text dispatches the reviewer for the MANUAL items: an item answered FAIL, or with no line (MISSING), makes the step FAIL; an item answered UNKNOWN (a human judgement) stays for the lead and does not fail. No reviewer: MANUAL items stay for the lead.
    A command that needs a file of a phase whose every task was skipped is not run (acceptance_skips): its line says SKIPPED and it fails nothing.
    The newest retry note of the step (the orch log's `retry` event for ACCEPTANCE_STEP) goes in front of the reviewer brief."""
    cfg, limit = project(workspace), _limit(workspace)
    repo, branch = repo_dir(workspace, cfg), work_branch(cfg, name)
    feature = str(stage).split("/phases/")[0]
    items = _run_items(read_text(os.path.join(workspace, WORK_DIR, feature, PLAN_FILE)))
    phases = acceptance_skips.skipped_phases(workspace, feature, repo, branch)
    reviewer = acceptance_skips.in_scope(reviewer, phases)
    try:
        wt = _add_worktree(repo, branch)
    except RuntimeError as e:
        return FAIL, f"cannot create a worktree of `{branch}`: {e}"
    nested, scripted = [], {}
    try:
        nested = _populate(repo, branch, wt, cfg)
        try:  # the project's setup (worktree_setup, worktree_requirements) runs before any prep or check; KEEP: the finally below removes the worktree
            worktree_setup.run_setup(workspace, stage, ACCEPTANCE_STEP, wt, cfg, keep=True)
        except RuntimeError as e:
            return FAIL, str(e)
        prep = [(ACCEPTANCE_CMD_TAG, c) for c in cfg.get("acceptance_prep") or []]
        reports = os.path.join(workspace, WORK_DIR, stage, REPORTS_DIR)
        prep_lines, prep_bad, prep_slow = run_items(prep, wt, runner, limit[0], keep=lambda n, out: _keep_failed_log(out, reports, n))
        items, skipped = acceptance_skips.split_items(items, phases, wt)
        lines, bad, slow = run_items(
            items,
            wt,
            runner,
            limit[0],
            keep=lambda n, out: _keep_failed_log(out, reports, prep_bad + n),
            hint=cfg.get(TESTCMD_HINT_KEY),
            flag=cfg.get(ACCEPTANCE_TIMING_FLAG_KEY),
            keep_all=lambda n, out: _keep_timing_log(out, reports, n),
        )
        lines, bad = prep_lines + lines + skipped, prep_bad + bad
        slow = prep_slow + slow
        scripted = count_row_items([text for tag, text in items if tag == ACCEPTANCE_EYES_TAG], wt)  # reads the files of WT: before the drop
    finally:
        _drop_worktree(repo, wt, nested)
    note = retry_note.latest_note(read_jsonl(os.path.join(workspace, WORK_DIR, stage, ORCH_LOG)), ACCEPTANCE_STEP)
    body_file = _write_pr_body(workspace, stage, reviewer)
    lines, not_pass, human = _apply_review(lines, items, branch, cfg, reviewer, note, scripted, body_file)
    verdict = FAIL if bad or not_pass else BLOCKED if slow else _passed_verdict(items, reviewer, human, scripted)
    body = "\n".join(lines)
    write_text(os.path.join(workspace, WORK_DIR, stage, ACCEPTANCE_FILE), f"# Acceptance of `{branch}`: {verdict}\n\n{body}\n")
    _record_slow(workspace, stage, slow, limit)
    manual = [ln for ln in lines if ln.startswith(f"- {ACCEPTANCE_MANUAL}")]
    head = _head(bad, not_pass, slow, limit, len(items) - len(manual), len(manual))
    return verdict, f"{head}; {len(manual)} {ACCEPTANCE_MANUAL} item(s) for the lead\n{body}"
