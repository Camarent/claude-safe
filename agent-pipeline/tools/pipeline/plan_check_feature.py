"""plan.py check: a feature folder's Plan.md and phases (check_feature and the phase rules)."""

import os
import re
import subprocess

from .ci_drift import drift
from .configuration import (
    ACCEPTANCE_CMD_TAG,
    FINAL_GATES_KEY,
    GATE_LABELS,
    GATES_KEY,
    MERGE_GATES_KEY,
    PLAN_FILE,
    REQUEST_FILE,
    project,
    repo_dir,
)
from .configuration.backlog_loop import BACKLOG_PHASE_STATUS_DONE
from .configuration.release import release_enabled
from .plan_check_publish import feature_root, publish_problems_in
from .plan_check_stage import check_stage
from .plan_check_task import workspace as workspace
from .plan_commands import command_findings
from .plan_files import (
    acceptance_items,
    checklist_items,
    phase_overlap,
    phases_ordered,
    plan_path,
    read_entries,
    read_phases,
    task_outputs,
    task_paths,
    tasks_path,
)
from .plan_gate_cmd import full_gate_problem
from .plan_phases import broken_phase_rows
from .plan_rules_done import acceptance_problems, done_when_problems, manual_tag, reads_as_prose, release_flag_problems
from .plan_shell_syntax import shell_syntax_problem
from .tasks import form_problem
from .util import read_text

GATE_RE = re.compile(r"^gate:\s*(uncertainty gate|owner step or real-data run|separate repo|30-task cap)\b", re.I)

MIN_PHASE, MAX_COMBINED = 10, 25


def ci_drift_warnings(d) -> list[str]:
    """-> [`ci-drift:` problem, an error in cs-plan check] for the project that owns .work folder D (see ci_drift.drift; a bad config yields none)."""
    ws = workspace(d)
    try:
        cfg = project(ws)
        repo = repo_dir(ws, cfg)
        return [f"ci-drift: {w}" for w in drift(repo, cfg)]
    except ValueError:
        return []


def phase_size_problems(phases) -> list[str]:
    """Mechanical plan-size rules over Plan.md: one phase = a stage (error); an estimate < 10 needs a valid `gate:` line (error); adjacent ungated phases whose estimates sum <= 25 (`combine:` warning)."""
    probs = [f"phase-shape: {PLAN_FILE} has one phase: this should be a stage, use stage-init"] if len(phases) == 1 else []
    gated = [bool(GATE_RE.match(p["goal"])) for p in phases]
    for p, g in zip(phases, gated, strict=True):
        if 0 < p["tasks"] < MIN_PHASE and not g:
            probs.append(
                f"phase-shape: {p['dir']}: estimate {p['tasks']} tasks (< {MIN_PHASE}) and the goal has no valid `gate: <reason>` line (uncertainty gate | owner step or real-data run | separate repo | 30-task cap)"
            )
    for i in range(1, len(phases)):
        x, y = phases[i - 1], phases[i]
        if x["tasks"] and y["tasks"] and not gated[i - 1] and not gated[i] and x["tasks"] + y["tasks"] <= MAX_COMBINED:
            probs.append(
                f"combine: {x['dir']} and {y['dir']} have no gate and {x['tasks'] + y['tasks']} estimated tasks together (<= {MAX_COMBINED}): make them one phase"
            )
    return probs


def is_shell(cmd) -> bool:
    """True when CMD parses as a shell command (`sh -n`); a sentence with `;` or `(` does not."""
    return subprocess.run(["sh", "-n", "-c", cmd], capture_output=True, check=False).returncode == 0


def _done_when_files(a, p, d):
    """Problems for the `done_when` files of phase P (folder D): see plan_rules_done.done_when_problems."""
    if not p["done_when"]:
        return []
    produced, lead = [], ""
    if os.path.exists(tasks_path(d)):
        lead = "\n".join(line for line in read_text(tasks_path(d)).splitlines() if re.search(r"\bops-\d+", line))
        produced = [x for e in read_entries(d) for x in task_paths(d, e["id"])]
    return done_when_problems(p, repo_dir(a.dir, project(a.dir)), produced, lead)


BUMP_PHASE = re.compile(r"(?i)\bbump\b[^|]*(\d+\.\d+\.\d+|version|changelog)|\bversion bump\b|\brelease v?\d+\.\d|\btag v\d")


def _done_when_commands(a, p, d):
    """Problems and `cmd:` warnings for the command of the done_when cell of phase P (a shell command only): its executable and path arguments must exist or be made by the plan."""
    if not p["done_when"] or not is_shell(p["done_when"]):
        return []
    produced = list(p["paths"])
    if os.path.exists(tasks_path(d)):
        produced += [x for e in read_entries(d) for x in task_paths(d, e["id"])]
    return command_findings(f"{p['dir']} done_when", p["done_when"], repo_dir(a.dir, project(a.dir)), produced)


def _gate_command_problems(a):
    """Problems for the pipeline.json gate commands: each `cmd` runs in the repo, so its executable and path arguments must exist."""
    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)
    return [
        m
        for key in (GATES_KEY, MERGE_GATES_KEY, FINAL_GATES_KEY)
        for g in cfg.get(key) or []
        for m in command_findings(f"pipeline.json {GATE_LABELS[key]} `{g['name']}`", g["cmd"], repo)
    ]


def _bump_phase_problems(a, phases):
    if not release_enabled(project(a.dir)):
        return []
    return [
        f"{p['dir']}: plans a version bump or release, but pipeline.json has a release section: the finish phase bumps (target = the vX.Y.Z in the {PLAN_FILE} goal) and tags itself; drop this phase"
        for p in phases
        if BUMP_PHASE.search(p["dir"] + " " + p["goal"])
    ]


def _done_when_shape_problems(a, p):
    """Problems for the done_when cell of phase P: empty, not a shell command, a sentence, or a leading cd into the repo. `MANUAL: <check>` is accepted as a manual check."""
    if not p["done_when"]:
        return [f"{p['dir']}: no done_when"]
    rest = manual_tag(p["done_when"])
    if rest is not None:
        return [] if rest else [f"{p['dir']}: done_when `MANUAL:` needs the check text after the colon"]
    probs = []
    if not is_shell(p["done_when"]):
        probs.append(f"{p['dir']}: done_when is not a shell command (`sh -n` fails): write one command, not a sentence")
    elif reads_as_prose(p["done_when"]):
        probs.append(f"{p['dir']}: done_when reads as a sentence, not a command: write the command that proves it, or `MANUAL: <what to check>`")
    repo = project(a.dir).get("repo") or ""
    if repo and re.match(rf"\s*cd\s+{re.escape(repo)}\b", p["done_when"]):
        probs.append(f"{p['dir']}: done_when starts with `cd {repo}` but the driver already runs it in {repo}: drop the cd")
    return probs


def _phase_link_problems(p, earlier):
    """Problems for phase P against the phases listed before it: shared paths, unknown or later depends."""
    probs = []
    for q in earlier:
        ov = phase_overlap(p["paths"], q["paths"])
        if ov and not phases_ordered([*earlier, p], p["dir"], q["dir"]):
            probs.append(f"{p['dir']} and {q['dir']} share paths: {ov[0]} / {ov[1]}")
    probs.extend(f"{p['dir']}: depends on unknown or later phase {dep}" for dep in p["depends"] if not any(dep in (q["dir"], q["dir"][3:]) for q in earlier))
    return probs


def _done_when_gate_problems(a, p):
    """`shell-syntax:` and `full-gate:` problems of the done_when cell of phase P; a `MANUAL:` check is skipped."""
    if not p["done_when"] or manual_tag(p["done_when"]) is not None:
        return []
    probs = []
    if is_shell(p["done_when"]) and (msg := shell_syntax_problem(p["done_when"])):
        probs.append(f"shell-syntax: {p['dir']} done_when: {msg}")
    if msg := full_gate_problem(p["done_when"], project(a.dir)):
        probs.append(f"full-gate: {p['dir']} done_when: {msg}")
    return probs


def _checklist_gate_problems(a, plan_md_text):
    """`shell-syntax:` (cmd lines) and `full-gate:` (every line) problems of the Plan.md acceptance checklist."""
    cfg = project(a.dir)
    probs = []
    for tag, text in acceptance_items(plan_md_text):
        if tag == ACCEPTANCE_CMD_TAG and (msg := shell_syntax_problem(text)):
            probs.append(f"shell-syntax: {PLAN_FILE} checklist `{text[:60]}`: {msg}")
        if msg := full_gate_problem(text, cfg):
            probs.append(f"full-gate: {PLAN_FILE} checklist `{text[:60]}`: {msg}")
    return probs


def _phase_problems(a, p, d, earlier):
    """-> (task count, problems) for phase P in folder D."""
    probs = _done_when_shape_problems(a, p) + _done_when_gate_problems(a, p)
    if manual_tag(p["done_when"]) is None:
        probs += _done_when_files(a, p, d) + _done_when_commands(a, p, d)
    if not os.path.isdir(d):
        probs.append(f"{p['dir']}: folder {d} missing")
    probs += _phase_link_problems(p, earlier)
    if not os.path.exists(tasks_path(d)):
        return 0, probs
    if p["status"] == BACKLOG_PHASE_STATUS_DONE and form_problem(
        tasks_path(d)
    ):  # finished before `Graph: depends`: it never runs again, and its order is not in the depends
        return len(read_entries(d)), probs
    k, pr = check_stage(d)
    return k, probs + [f"{p['dir']}/{m}" for m in pr]


def _produced_paths(fdir, phases) -> list[str]:
    """-> the files the feature makes: the Predicted paths of each phase row, and the Predicted paths and `Outputs:` of each task of each phase folder under FDIR."""
    out = []
    for p in phases:
        d = os.path.join(fdir, "phases", p["dir"])
        out += p["paths"]
        if os.path.exists(tasks_path(d)):
            for e in read_entries(d):
                out += task_paths(d, e["id"]) + task_outputs(read_text(os.path.join(d, f"{e['id']}.md")))
    return out


def _plan_head_problems(a, phases, fdir):
    """Problems for Plan.md itself: phase sizes, the acceptance checklist."""
    probs = broken_phase_rows(read_text(plan_path(a))) + phase_size_problems(phases)
    if not checklist_items(read_text(plan_path(a))):
        probs.append(f"{PLAN_FILE}: `## Acceptance checklist` is missing or empty: one `- cmd:` or `- eyes:` line per checkable end-state item")
    checklist = acceptance_problems(read_text(plan_path(a)), repo_dir(a.dir, project(a.dir)), _produced_paths(fdir, phases))
    return probs + checklist + _gate_command_problems(a) + _checklist_gate_problems(a, read_text(plan_path(a)))


def check_feature(a, fdir) -> tuple[int, list[str]]:
    """-> (task count, problems) for Plan.md and every phase folder with a TASKS.md."""
    phases = read_phases(a)
    if not phases and not os.path.exists(os.path.join(fdir, PLAN_FILE)):
        return 0, [f"{fdir}/{PLAN_FILE} missing"]
    probs, n = _plan_head_problems(a, phases, fdir), 0
    for i, p in enumerate(phases):
        k, pr = _phase_problems(a, p, os.path.join(fdir, "phases", p["dir"]), phases[:i])
        n += k
        probs += pr
    probs += _bump_phase_problems(a, phases)
    mds = [t for t in (tasks_path(os.path.join(fdir, "phases", p["dir"])) for p in phases) if os.path.exists(t)]
    return n, probs + release_flag_problems(mds)


def request_problems(d) -> list[str]:
    """-> the PUBLISH problems of folder D against the request copy (`request.md`) in its feature folder; [] when there is none."""
    root = feature_root(d)
    return publish_problems_in(root, read_text(os.path.join(root, REQUEST_FILE)))
