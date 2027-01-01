"""The red checks a fix plan must answer: one finding per red check of a failed step's report, and the brief text on what may have broken them.

A fix plan for a red CI once got every backlog entry of the batch and the words "plan every entry", and planned the four merged entries again. So it gets the
red checks as findings (the rows of open_findings, like those of an audit) and the commits since the last green run, and the entries only as done."""

import os
import re
from collections.abc import Generator, Iterable

from . import gitx, pr_mode
from .configuration import AUDIT_STEP_PREFIX, DONE, EV_DISPATCH, EV_REPORT, FINAL_TEST_STEPS, PASS, SCRIPT, SEVERITY_WRONG
from .configuration.entry_flow import ENTRY_HEADER, ENTRY_ID_PATTERN, FIX_COMMITS_MAX, FIX_SCOPE_PREFIX
from .configuration.pr_gates import CI_FAILED_TESTS, CI_READ_STEP, CI_RED_PREFIX, FINDINGS_BRIEF_MARK
from .feature_entries import feature_of_stage_dir, folder_entries, stage_entries
from .fix_cover import answered_by
from .open_findings import rows, whole_report
from .pr_checks import ci_off
from .steps_history import history
from .steps_phase import step
from .task_text import field
from .util import read_text

_CI_RE = re.compile(rf"{re.escape(CI_RED_PREFIX)}\S+ at \S+: (?P<jobs>.*?)(?:{re.escape(CI_FAILED_TESTS)}(?P<tests>.*))?$", re.M)
_TEST_SEP_RE = re.compile(r", (?![^(]*\))")  # the comma between two test names, not one inside `name (Class)`
_GATE_RE = re.compile(r"^(?:gate (?P<name>.+?): FAILED|FAIL) \(\S+s\) (?P<cmd>.+)$", re.M)  # final_check: a red gate, a red Test line
_ALERT_RE = re.compile(r"^## (?P<rule>.+ \(.+\))\n- path: (?P<path>.*)\n- symbol: .*\n- message: (?P<text>.*)$", re.M)  # pr_findings_brief
_BRIEF_RE = re.compile(rf"{re.escape(FINDINGS_BRIEF_MARK)}(\S+)")


def _texts(report: str) -> list[tuple[str, str]]:
    """-> (place, text) of each red check the text REPORT of a failed step names, each once."""
    text = "\n".join([report, *map(read_text, _BRIEF_RE.findall(report))])
    found: list[tuple[str, str]] = []
    for ci in _CI_RE.finditer(text):
        found.append(("", f"red CI checks: {ci['jobs'].strip()}"))
        found += [("", f"failed test on CI: {name}") for name in _TEST_SEP_RE.split((ci["tests"] or "").strip()) if name]
    found += [("", f"red gate {m['name']}: {m['cmd']}" if m["name"] else f"red test command: {m['cmd']}") for m in _GATE_RE.finditer(text)]
    found += [(m["path"], f"{m['rule']}: {m['text']}") for m in _ALERT_RE.finditer(text)]
    return list(dict.fromkeys(found))


def check_rows(failed: Iterable[tuple[str, str]]) -> list[dict]:
    """-> the findings of the FAILED steps, (step id, report path) pairs: one per red check, and the whole report of a step that names none."""
    found = []
    for step_id, path in failed:
        items = [{"severity": SEVERITY_WRONG, "file": place, "text": text} for place, text in _texts(read_text(path))]
        found += rows(step_id, items) or [whole_report(step_id)]
    return found


def ci_read_phase(a, cfg: dict, evs: list[dict], rnd: int) -> Generator[list[dict], None, tuple[list[dict], list[str]]]:
    """Before the audit fix plan of round RND of a stage with a PR: one read of its CI (pr_ready.ci_read). -> (the findings of the red checks, the report that
    names them): a red check of the pushed head goes into this round, not into one more after it. ([], []) when CI is not known to be red."""
    if not pr_mode.pr_active(a) or ci_off(cfg):
        return [], []
    sid = f"{CI_READ_STEP}-{rnd}"
    yield [step(sid, SCRIPT, None, pr_mode.cmd(a, pr_mode.sweep_name(a), CI_READ_STEP), {DONE}, None, "before the fix plan: is CI red on the pushed head?")]
    report = next((e["file"] for e in reversed(history(evs, sid)) if e["ev"] == EV_REPORT), "")
    path = os.path.join(a.dir, report)
    return (check_rows([(sid, path)]), [report]) if report and _texts(read_text(path)) else ([], [])


def last_green(evs: list[dict]) -> str:
    """-> the stage head the newest green final test ran on, from the stage log EVS; "" when none is on record."""
    heads = {e["id"]: e["head"] for e in evs if e.get("ev") == EV_DISPATCH and e.get("task") in FINAL_TEST_STEPS and e.get("head")}
    return next((heads[e["id"]] for e in reversed(evs) if e.get("ev") == EV_REPORT and e.get("verdict") in (DONE, PASS) and e.get("id") in heads), "")


def _commits(repo: str, green: str, branch: str) -> str:
    """-> the brief text on the commits of BRANCH since GREEN, the last green head; "" when there is none or git cannot say."""
    listed = gitx.try_text(repo, "log", "--oneline", f"--max-count={FIX_COMMITS_MAX}", f"{green}..{branch}").strip() if green else ""
    return f" The last green run was on {green[:12]}. The cause is most likely in the commits since then:\n{listed}\n" if listed else ""


def checks_clause(root: str, stage: str, repo: str, evs: list[dict], branch: str) -> str:
    """-> the brief text of a fix plan for red checks: what is done and gets no task, and the commits of BRANCH in REPO since the last green run."""
    ids = ", ".join(entry.id for entry in stage_entries(root, stage))
    done = (
        f" The backlog entries {ids} are built, reviewed and merged: they are done and get no task, and no task of this plan has an `{ENTRY_HEADER}:` header "
        f"(`{FIX_SCOPE_PREFIX}`)."
        if ids
        else ""
    )
    return f" Every planned task of the stage is merged. Plan only what turns the red checks green.{done}{_commits(repo, last_green(evs), branch)}"


def answers_checks(asked: list[dict] | None) -> bool:
    """-> True when ASKED, the findings of a fix-plan round, are red checks and not the findings of audits."""
    return bool(asked) and not any(row["audit"].startswith(AUDIT_STEP_PREFIX) for row in asked or ())


def entry_problems(stage_dir: str, texts: dict[str, str], asked: list[dict]) -> list[str]:
    """-> one `fix-scope:` problem per task of TEXTS, those a plan for the red checks ASKED added to STAGE_DIR, that plans a backlog entry again: its
    `Entry:` header names one, or its title does and it answers no check. A task that fixes a check may name in its title the entry that broke it."""
    known = {entry.id for entry in folder_entries(feature_of_stage_dir(stage_dir))}
    found = []
    for tid, text in texts.items():
        title = "" if answered_by(text, asked) else text.lstrip().split("\n", 1)[0]
        places = {f"`{ENTRY_HEADER}:` header": " ".join(field(text, ENTRY_HEADER)), "title": title}
        named = {place: sorted(known.intersection(re.findall(ENTRY_ID_PATTERN, words))) for place, words in places.items()}
        if where := " and ".join(f"its {place} names {', '.join(ids)}" for place, ids in named.items() if ids):
            found.append(f"{FIX_SCOPE_PREFIX} {tid} plans a merged and done entry again ({where}): plan only the red checks, with no `{ENTRY_HEADER}:` header")
    return found
