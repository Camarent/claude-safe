"""plan.py check: PUBLISH, UX and UI registry problems, and the shared path helpers of a feature folder."""

import os
import re

from .configuration import (
    E2E_ADVISORY_PREFIX,
    E2E_PREFIX,
    PUBLISH_BUILD,
    PUBLISH_CWD,
    PUBLISH_FILES,
    PUBLISH_LINE_RE,
    PUBLISH_OUT,
    PUBLISH_PAGE,
    PUBLISH_RE,
    SHARED_MIN,
    SHARED_WAVE_MIN,
    TASKS_FILE,
    UI_FLAG_PREFIX,
    ConfigError,
    is_ui_path,
    project,
    publish_entries,
    registry_files_of,
)
from .plan_check_task import workspace
from .plan_edges import task_conflict, test_commands
from .plan_files import is_finish_phase, is_mid_phase, read_entries, task_path_modes, task_paths, tasks_path
from .plan_lint import classify_shared
from .plan_rules_done import same_plan_path
from .plan_rules_gates import transitive_deps
from .plan_ui import declared_ui, title_says_ui
from .plan_wave_chain import depends_closure
from .task_text import has_e2e_task, is_audit_fix
from .tasks import parse_flags
from .util import read_text
from .ux_flows import covering, flows_file, flows_rel, path_problem, variables
from .ux_flows import read as read_flows


def overlap_problems(d, ents) -> list[str]:
    """One problem per pair of tasks whose Predicted paths conflict (plan_edges.task_conflict, which the scheduler asks too) and where neither depends on the other, directly or through other tasks (plan_wave_chain.depends_closure), whatever their order. Each task file is read once."""
    modes = {e["id"]: task_path_modes(d, e["id"]) for e in ents}
    closure, test_cmd = depends_closure(ents), test_commands(workspace(d))
    probs = []
    for i, x in enumerate(ents):
        for y in ents[i + 1 :]:
            if x["id"] in closure[y["id"]] or y["id"] in closure[x["id"]]:
                continue
            ov = task_conflict(modes[x["id"]], modes[y["id"]], test_cmd)
            if ov:
                probs.append(
                    f"{x['id']} and {y['id']} share paths: {ov[0]} / {ov[1]} (a file is shared only as `(rows)` of .jsonl/.tsv/.csv/.ndjson; a `(mass)` or unannotated entry never shares: make one depend on the other, `plan.py task --depends N`)"
                )
    return probs


def listings(d, ents) -> dict[str, list[tuple[str, str]]]:
    """-> {path: [(task id, mode)]} over the Predicted paths of the stage's tasks."""
    users: dict[str, list[tuple[str, str]]] = {}
    for e in ents:
        for f, mode in dict.fromkeys(task_path_modes(d, e["id"])):
            users.setdefault(f, []).append((e["id"], mode))
    return users


def _run_side_by_side(closures, a, b) -> bool:
    return a != b and a not in closures[b] and b not in closures[a]


def shared_warnings(d, ents) -> list[str]:
    """`shared:` warning (never fails a check), once per file where SHARED_WAVE_MIN or more tasks that list it may not run side by side (plan_edges.task_conflict) and have no depends path between them, directly or through others (plan_rules_gates.transitive_deps): those tasks run side by side and may chain or collide. Tasks ordered by a depends path give no warning. A file listed by SHARED_MIN or more tasks that is a `shared-file:` error is left to that error. Silent for a line-based file all its tasks of the group list as `(rows)`, and for a directory or glob entry (plan_lint.classify_shared)."""
    closures, test_cmd = {e["id"]: transitive_deps(ents, e["id"]) for e in ents}, test_commands(workspace(d))
    out = []
    for f, es in listings(d, ents).items():
        if len(es) >= SHARED_MIN and classify_shared(f, [m for _, m in es]) == "error":
            continue
        same = [(t, m) for t, m in es if any(_run_side_by_side(closures, t, u) and task_conflict([(f, m)], [(f, n)], test_cmd) for u, n in es)]
        if not same or not classify_shared(f, [m for _, m in same], SHARED_WAVE_MIN):
            continue
        ids = ", ".join(t for t, _ in same)
        out.append(
            f"shared: {f} is listed by {ids} ({len(same)} tasks with no depends path between them): give it one owner task or per-feature files so they can run in order; for a data file, splitting it into per-topic files as its own mass task first lets the rest run in parallel (planning.md: shared registry files)"
        )
    return out


def registry_problems(d, ents) -> list[str]:
    """-> a problem for each task whose text matches a pipeline.json `registry_files` rule but whose Predicted paths lack the registry file: two such tasks running side by side would both edit it (one lists it, the other does not, so the overlap rule never saw them) and conflict at the merge. Listing it makes the overlap rule order them by depends."""
    try:
        rules = registry_files_of(project(workspace(d)))
    except ConfigError:
        return []
    out = []
    for e in ents:
        text = read_text(os.path.join(d, f"{e['id']}.md"))
        listed = task_paths(d, e["id"])
        out += [
            f"{e['id']}: its text matches the `registry_files` rule `{r['when']}` but Predicted paths does not list {r['path']}: list it (tasks that edit it never run side by side)"
            for r in rules
            if re.search(r["when"], text, re.I) and not any(same_plan_path(p, r["path"]) for p in listed)
        ]
    return out


def stage_produced(d, ents) -> list[str]:
    """-> every Predicted path of the stage's tasks: the paths a command of the stage may name because the plan makes them."""
    return [p for e in ents for p in task_paths(d, e["id"])]


PUBLISH_PROBLEM_PREFIX = "publish: "

PUBLISH_RECIPE_PREFIX = "publish-recipe: "


def _publish_scope(entry):
    """-> the paths whose change republishes ENTRY: its cwd dir, the path arguments of its build command (the course or app folder it builds, a build script), its page and its published files. A build argument may sit below the cwd, so the cwd alone misses a nested-repo folder."""
    scope = [entry[PUBLISH_PAGE], *entry[PUBLISH_FILES].values()]
    cwd = entry[PUBLISH_CWD].strip("./")
    if cwd:
        scope = [cwd]
    for word in entry[PUBLISH_BUILD].split():
        path = word.removeprefix("./").rstrip("/")
        if "/" in path and not word.startswith(("-", "/")) and PUBLISH_OUT not in word:  # a bare word (`./tool`) is a script the cwd covers
            scope.append(path)
    return scope


def _feature_paths(d, ents):
    """-> the Predicted paths of this stage, and of every phase of its feature (a PUBLISH line sits in the last phase, the paths of the course may be in an earlier one)."""
    paths = stage_produced(d, ents)
    root = feature_root(d)
    for t in tasks_files(root)[1:]:
        pd = os.path.dirname(t)
        if os.path.abspath(pd) != os.path.abspath(d):
            paths += [p for e in read_entries(pd) for p in task_paths(pd, e["id"])]
    return paths


def publish_problems(d, ents) -> list[str]:
    """-> [`publish:` problem] when the stage (not a mid phase) or its feature changes paths of a `publish` entry of pipeline.json and no TASKS.md of the feature carries a `PUBLISH:` line or the flag `no-publish`: the republish step would not run and the artifact stays stale. A bad publish config yields none."""
    try:
        entries = publish_entries(project(workspace(d)))
    except ConfigError:
        return []
    if is_mid_phase(tasks_path(d)):
        return []  # the last phase republishes; its check sees every phase's paths
    files = tasks_files(feature_root(d))
    if any(publish_urls(read_text(t)) or not parse_flags(t)["publish"] for t in files):
        return []
    paths = _feature_paths(d, ents)
    hit = sorted(u for u, e in entries.items() if any(same_plan_path(p, s) for p in paths for s in _publish_scope(e)))
    if not hit:
        return []
    return [
        f"{PUBLISH_PROBLEM_PREFIX}the plan changes paths of the `publish` entry {', '.join(hit)} but no {TASKS_FILE} has a `PUBLISH: <url>` line: add it so the artifact is republished, or set `flags: no-publish` when the artifact must stay as it is"
    ]


def publish_recipe_problems(d) -> list[str]:
    """-> [`publish-recipe:` problem] for each URL of a `PUBLISH:` line in the stage TASKS.md that has no `publish` recipe in pipeline.json (the republish step cannot build it). A bad publish config yields none."""
    try:
        entries = publish_entries(project(workspace(d)))
    except ConfigError:
        return []
    missing = sorted(publish_urls(read_text(tasks_path(d))) - set(entries))
    if not missing:
        return []
    return [f"{PUBLISH_RECIPE_PREFIX}PUBLISH: {', '.join(missing)} has no `publish` recipe in pipeline.json: add the entry, or drop the line"]


UX_FLOWS_WARN_PREFIX = "ux-flows: "  # a warning line: never fails a check (errors_of)
UX_FLOWS_UI_PREFIX = "ux-flows-ui: "  # the error line of a `ui` stage: an uncovered UI file fails the check (KIND_LEVELS: error)


def ux_flows_findings(d, ents, repo) -> list[str]:
    """-> problems for the configured `ux_flows` file (missing and not made by the plan, or invalid) and a `ux-flows:` warning naming the UI files of the plan that no flow covers. [] when none is configured."""
    cfg = project(workspace(d))
    v = variables(read_text(tasks_path(d)))
    path, rel = flows_file(repo, cfg, v), flows_rel(cfg, v)
    if not path or "<" in rel:
        return []  # none configured, or a `<name>` placeholder the stage does not fill (UX-VARS): nothing to check yet
    if path_problem(rel):
        return [f"ux_flows: {path_problem(rel)}"]
    produced = stage_produced(d, ents)
    if not os.path.exists(path):
        return [] if any(same_plan_path(p, rel) for p in produced) else [f"ux_flows: {rel} is missing in the repo and no task creates it"]
    flows, probs = read_flows(path)
    if probs:
        return [f"ux_flows: {p}" for p in probs]
    return _uncovered_ui_warning(cfg, rel, produced, flows, parse_flags(tasks_path(d))["ui"])


def _uncovered_ui_warning(cfg, rel, produced, flows, ui_stage) -> list[str]:
    """-> the line naming the UI files of the plan no flow covers, [] when all are covered.
    An error when UI_STAGE (the `ui` flag), else the `ux-flows:` warning."""
    changed = [p for p in produced if is_ui_path(p, cfg) and not same_plan_path(p, rel)]
    _, loose = covering(flows, changed)
    if not loose:
        return []
    prefix = UX_FLOWS_UI_PREFIX if ui_stage else UX_FLOWS_WARN_PREFIX
    return [
        f"{prefix}UI files of the plan that no flow of {rel} covers: {', '.join(sorted(set(loose))[:5])}: add a flow (or a `covers` glob) in the same task, or the audit reports them UNVERIFIED"
    ]


def _stage_has_ui_task(d, ents, cfg) -> bool:
    """True when one task of the stage is a UI task: a Predicted path is_ui_path, a `UI: yes` line, or a title with `UI: yes`."""
    for e in ents:
        text = read_text(os.path.join(d, e["id"] + ".md"))
        if declared_ui(text) == "yes" or title_says_ui(e["title"]):
            return True
        if any(is_ui_path(p, cfg) for p in task_paths(d, e["id"])):
            return True
    return False


def _advisory_only_e2e(d, ents) -> bool:
    """-> True when a missing e2e task is only advisory: D is a finish phase, or every task of ENTS is a fix task (`Audit-fix: yes`)."""
    if is_finish_phase(tasks_path(d)):
        return True
    return all(is_audit_fix(read_text(os.path.join(d, e["id"] + ".md"))) for e in ents)


def ui_e2e_problems(d, ents, fix_plan: bool = False) -> list[str]:
    """-> the `e2e:` error when TASKS.md has the `ui` flag and no task has a Done line naming an end-to-end flow against a real server or browser (E2E_DONE_RE). A finish phase or a stage of fix tasks gets the `e2e-advisory:` warning instead (_advisory_only_e2e). [] for a stage without the ui flag, with the `no-e2e` flag, without tasks, without a UI task (ui_flag_problems reports that), or for a FIX_PLAN round (a fix-plan round is never blocked by this rule)."""
    flags = parse_flags(tasks_path(d))
    if fix_plan or not ents or not flags["ui"] or not flags["e2e"]:
        return []
    if not _stage_has_ui_task(d, ents, project(workspace(d))):
        return []
    if has_e2e_task(d, ents, skip_fix=True):
        return []
    if _advisory_only_e2e(d, ents):
        return [
            f"{E2E_ADVISORY_PREFIX} ui stage of a finish phase or of fix tasks: no task has a Done line naming an end-to-end flow against a real server or browser: advisory, the plan still passes"
        ]
    return [f"{E2E_PREFIX} ui stage: no task has a Done line naming an end-to-end flow against a real server or browser: add a final e2e task"]


def ui_flag_problems(d, ents) -> list[str]:
    """-> one `ui-flag:` error per task whose `UI:` line disagrees with its Predicted paths or its title: `UI: no` while a Predicted path passes is_ui_path, or a title with `UI: yes` while the task file says `UI: no`. A task with no `UI:` line is not checked. A stage with the `ui` flag and no UI task (_stage_has_ui_task) gets one error telling the planner to drop the flag."""
    cfg = project(workspace(d))
    probs = []
    if ents and parse_flags(tasks_path(d))["ui"] and not _stage_has_ui_task(d, ents, cfg):
        probs.append(
            f"{UI_FLAG_PREFIX} stage: the ui flag is set but no task has a UI Predicted path, a `UI: yes` line or a title with `UI: yes`: drop the ui flag from {TASKS_FILE}"
        )
    for e in ents:
        declared = declared_ui(read_text(os.path.join(d, e["id"] + ".md")))
        ui_files = [p for p in task_paths(d, e["id"]) if is_ui_path(p, cfg)]
        if declared == "no":
            if ui_files:
                probs.append(f"{UI_FLAG_PREFIX} {e['id']}: UI: no but a Predicted path is a UI file ({', '.join(ui_files)}): set UI: yes")
            if title_says_ui(e["title"]):
                probs.append(f"{UI_FLAG_PREFIX} {e['id']}: the title says UI: yes but the task file does not: set UI: yes in the task file")
    return probs


def publish_urls(text) -> set[str]:
    """-> the set of whole URLs on every `PUBLISH:` line of text."""
    return {u for line in re.findall(PUBLISH_LINE_RE, text, re.I | re.M) for u in re.split(r"[\s,;]+", line) if u}


def feature_root(d) -> str:
    """-> the feature folder of D: D itself, or the folder above `phases/` for a phase stage."""
    parent = os.path.dirname(d)
    return os.path.dirname(parent) if os.path.basename(parent) == "phases" else d


def tasks_files(root) -> list[str]:
    """-> the TASKS.md paths of the feature folder ROOT: its own, then one per phase."""
    out = [os.path.join(root, TASKS_FILE)]
    phases = os.path.join(root, "phases")
    if os.path.isdir(phases):
        out += [os.path.join(phases, p, TASKS_FILE) for p in sorted(os.listdir(phases))]
    return out


def publish_problems_in(root, goal) -> list[str]:
    """-> problem when the request GOAL has a `PUBLISH:` line that no TASKS.md under ROOT carries (the driver's republish step reads only TASKS.md)."""
    if not re.search(PUBLISH_RE, goal, re.I | re.M):
        return []
    have = set().union(*(publish_urls(read_text(t)) for t in tasks_files(root)))
    missing = sorted(publish_urls(goal) - have)
    if not missing:
        return []
    return [
        f"{TASKS_FILE}: the request's `PUBLISH:` line names {', '.join(missing)}; copy it verbatim into {TASKS_FILE} (the republish step reads only that file)"
    ]
