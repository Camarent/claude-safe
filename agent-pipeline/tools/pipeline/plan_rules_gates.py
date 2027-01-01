"""Gate and path rules of plan_rules: task-number mentions and prereqs, docs wave and target, task size, protected gates, untracked Predicted paths."""

import fnmatch
import glob
import os
import re
import subprocess

from . import gitx, worktree_base
from .configuration import (
    DOC_PATHS,
    DOCS_WAVE_DIR,
    DOCS_WAVE_PREFIX,
    PIN_TESTS_NOT_SIZED,
    PREREQ_WARN_PREFIX,
    TASK_DIR_WEIGHT,
    TASK_FILES_FAIL,
    TASKS_FILE,
)
from .plan_files import paths_in, task_type, written_depends
from .plan_pins import pinning_tests
from .util import read_text

PROTECTED_AUDIT_RE = re.compile(r"(?im)^\W*protected gate\s+([\w .-]+?)[\s*]*:[\s*]*(.+)$")  # also `- **Protected gate x**: a, b` and `| protected gate z: q |`
TASK_MENTION_RE = re.compile(r"(?<![\w./-])task-(\d+)(?![\w/-])")  # a path part such as /x/task-1/repo (job worktree folder) is not a mention
OTHER_SCOPE_RE = re.compile(r"\btask-\d+\s+(?:of|in)\s+(?:phase|stage)\b", re.I)  # `task-3 of phase 01`: a task of another phase, not of this stage


def _reach(ents, tid, deps_of) -> set:
    """-> the ids TID reaches through deps_of(entry), directly or through other tasks."""
    by = {e["id"]: e for e in ents}
    seen: set = set()
    todo = list(deps_of(by[tid])) if tid in by else []
    while todo:
        t = todo.pop()
        if t not in seen:
            seen.add(t)
            todo += deps_of(by[t]) if t in by else []
    return seen


def transitive_deps(ents, tid) -> set:
    """-> the ids TID depends on, directly or through other tasks."""
    return _reach(ents, tid, written_depends)


def _engine_deps(e) -> list:
    """The dependencies the engine orders by: the ids of the bullet and of the task file's Depends line."""
    return e["depends"]


def check_unlisted_prereq(d, e, ents) -> list[str]:
    """`prereq:` warning (never fails a check): the task file names another task of the stage that the task does not depend on, directly or through others, and that does not depend on it either. Work the brief needs from such a task is not there when the task starts; add the dependency with `cs-plan edit-task --id N --depends M`."""
    tid = e["id"]
    by = {x["id"]: x for x in ents}
    body = re.split(r"(?m)^## ADDENDUM", read_text(os.path.join(d, tid + ".md")), maxsplit=1)[
        0
    ]  # a retry addendum is the lead's note of the moment, not the plan
    text = "\n".join(ln for ln in body.splitlines() if not ln.startswith(("#", "Wave:", "Pattern:", "Depends:")))
    named = {f"task-{n}" for n in TASK_MENTION_RE.findall(OTHER_SCOPE_RE.sub("", text))} - {tid}
    held = _reach(ents, tid, _engine_deps)
    late = sorted(
        (t for t in named if t in by and t not in held and tid not in _reach(ents, t, _engine_deps)),
        key=lambda t: int(t[5:]),
    )
    return (
        [
            f"{PREREQ_WARN_PREFIX} {tid}: names {', '.join(late)} but does not depend on it: if it needs that work, `cs-plan edit-task --id {tid[5:]} --depends {late[0][5:]}`"
        ]
        if late
        else []
    )


def is_docs_path(path) -> bool:
    return any(fnmatch.fnmatch(path, g) for g in (*DOC_PATHS, DOCS_WAVE_DIR + "*"))


def check_docs_wave(d, e, ents) -> list[str]:
    """`docs-wave:` error: every Predicted path of the task is a docs path (`*.md` or under `docs/`) and no code task of the stage has a depends path to or from it, direct or through others. The docs then stand apart from the code they describe; add a dependency with `cs-plan edit-task --id N --depends M`."""
    tid = e["id"]
    own = paths_in(read_text(os.path.join(d, tid + ".md")))
    if not own or not all(is_docs_path(p) for p in own):
        return []
    held = transitive_deps(ents, tid)
    code = [x["id"] for x in ents if x["id"] != tid and any(not is_docs_path(p) for p in paths_in(read_text(os.path.join(d, x["id"] + ".md"))))]
    linked = [t for t in code if t in held or tid in transitive_deps(ents, t)]
    if not code or linked:
        return []
    unlinked = sorted(code, key=lambda t: int(t[5:]))
    return [
        f"{DOCS_WAVE_PREFIX} {tid}: all Predicted paths are docs but no depends path joins it to a code task ({', '.join(unlinked)}): if the docs need that work, name its code file on the `Inputs:` line and `cs-plan edit-task --id {tid[5:]} --depends {unlinked[0][5:]}`"
    ]


DOCS_LINE_RE = re.compile(r"^\s*docs\s*:\s*\S", re.I | re.M)


def check_docs_target(tasks_md, workspace) -> list[str]:
    """Problem when TASKS.md has the `docs` flag but the final-docs step would find no target: a `docs:` line in TASKS.md or PROGRESS.md, or an existing `docs/` folder in the workspace. A `## Docs` section in CLAUDE.md alone does not count (it may say "No docs folder yet"). Without one the step ends BLOCKED, so the plan check stops it earlier."""
    from .tasks import parse_flags

    if not parse_flags(tasks_md)["docs"]:
        return []
    if DOCS_LINE_RE.search(read_text(tasks_md)) or DOCS_LINE_RE.search(read_text(os.path.join(workspace, "PROGRESS.md"))):
        return []
    if os.path.isdir(os.path.join(workspace, "docs")):
        return []
    return [
        f"flags: docs is set but there is no docs target: no `docs/` folder in the workspace and no `docs: <folder>` (or `docs: skip`) line in {TASKS_FILE} or PROGRESS.md"
    ]


BULK_RE = re.compile(r"\b(\d[\d,]*)\s+(?:[\w-]+\s+){0,2}?(?:rows|items|cards|prompts|answers|findings|sentences|ids|entries|questions)\b", re.I)
BULK_MIN = 100


def _bulk_warning(tid, text):
    """`size:` warning when a hand-edit task names BULK_MIN or more rows/items (not a script or report task)."""
    if task_type(text) == "report" or "script" in text.split("\n", 1)[0].lower():
        return []
    for m in BULK_RE.finditer(text):
        if int(m[1].replace(",", "") or 0) >= BULK_MIN:
            return [f"size: {tid}: names {m[0]!r}: split by id range (disjoint rows share a wave with (rows)), at most ~60 rows per task"]
    return []


def predicted_weight(text, pinners=frozenset()) -> int:
    """-> the size of a task file's Predicted paths in files: a directory or glob entry counts as TASK_DIR_WEIGHT files. With PIN_TESTS_NOT_SIZED, the PINNERS test files (plan_pins.pinning_tests) are not counted."""
    paths = set(paths_in(text)) - (pinners if PIN_TESTS_NOT_SIZED else frozenset())
    return sum(TASK_DIR_WEIGHT if p.endswith("/") or glob.has_magic(p) else 1 for p in paths)


def check_task_size(d, tid, repo=None) -> list[str]:
    """Problems for one task file: more than TASK_FILES_FAIL predicted files (error); a `size:` warning for a hand edit over BULK_MIN rows. REPO, when given, lets the pin tests of the task's data files go uncounted."""
    text = read_text(os.path.join(d, tid + ".md"))
    n = predicted_weight(text, pinning_tests(text, repo) if repo else frozenset())
    if n > TASK_FILES_FAIL:
        return [f"{tid}: {n} predicted files (> {TASK_FILES_FAIL}): too big for one dev, architect: split by seam (one concern or module per task)"]
    return _bulk_warning(tid, text)


def protected_gates(workspace, cfg) -> list[tuple[str, list[str]]]:
    """-> [(name, [glob])] from pipeline.json `protected_gates` ([{name, paths}]) and `protected gate <name>: <globs>` lines of the audit file."""
    out = [(str(g["name"]), [str(x) for x in g["paths"]]) for g in cfg.get("protected_gates") or [] if isinstance(g, dict) and g.get("name") and g.get("paths")]
    audit = os.path.join(workspace, str(cfg.get("audit_file") or "AUDIT.md"))
    out.extend(
        (m[1].strip(), [x.strip("`>| ") for x in m[2].split("|")[0].replace("**", "").split(",") if x.strip("`>| ")])
        for m in PROTECTED_AUDIT_RE.finditer(read_text(audit) if os.path.exists(audit) else "")
    )
    return out


def covers(glob_, path) -> bool:
    g = glob_.rstrip("/")
    return fnmatch.fnmatch(path, g) or path.startswith(g + "/") or fnmatch.fnmatch(os.path.basename(path), g)


def check_gate_mentions(d, tid, gates) -> list[str]:
    """`gate:` warnings (never fail a check) for one task: a Predicted path covered by a protected gate whose name the task text does not mention (the dev finds the insert-only gate only when the suite goes red)."""
    text = read_text(os.path.join(d, tid + ".md"))
    paths, probs = paths_in(text), []
    for name, globs in gates:
        hit = next((p for p in paths for g in globs if covers(g, p)), None)
        if hit and name.lower() not in text.lower():
            probs.append(
                f"gate: {tid}: edits {hit}, covered by protected gate `{name}`, but the task does not name it: state the gate and its expected new behaviour"
            )
    return probs


def _repo_paths(paths):
    return [p for p in dict.fromkeys(paths) if not os.path.isabs(p) and ".." not in p.split("/")]


def _repo_state(repo, paths):
    """-> (tracked files set, ignored PATHS set) for one repo, or None when REPO is no git work tree or git fails."""
    try:
        if gitx.run(repo, "rev-parse", "--is-inside-work-tree").returncode:
            return None  # no repo: check_git_paths reports it
        tracked = set(gitx.run(repo, "ls-files", "-z").stdout.split("\0"))
        ignored = set()
        if paths:
            r = gitx.run(repo, "check-ignore", "--stdin", "-z", stdin_text="\0".join(paths) + "\0")
            ignored = set(r.stdout.split("\0"))
    except (OSError, subprocess.TimeoutExpired):
        return None
    return tracked, ignored


def _by_repo(repo, paths):
    """-> {nested repo dir ("" = REPO): [path relative to that repo]} for the repo-relative PATHS."""
    groups: dict[str, list[str]] = {"": []}
    repos = worktree_base.nested_repos(repo)
    for p in _repo_paths(paths):
        sub = worktree_base.nested_repo_of(p, repos)
        groups.setdefault(sub, []).append(p[len(sub) + 1 :] if sub else p)
    return groups


def git_state(repo, paths) -> dict[str, tuple[set[str], set[str]] | None]:
    """-> {nested repo dir ("" = REPO): (tracked set, ignored set) or None}: `ls-files -z` and `check-ignore --stdin -z` once per repo, run inside the nested repo for a path under one; None for a repo that is no git work tree or whose git fails."""
    return {sub: _repo_state(os.path.join(repo, sub), ps) for sub, ps in _by_repo(repo, paths).items()}


def untracked_problems(paths, repo, state=None) -> list[str]:
    """Problems (no task id prefix) for Predicted PATHS: one that exists but is untracked, or that git ignores (the dev's commit would not hold it), judged in the nested repo that holds it. A path a task has yet to create does not exist, so it is not flagged. STATE = git_state() over the whole stage (else computed here)."""
    probs = []
    state = git_state(repo, paths) if state is None else state
    for sub, ps in _by_repo(repo, paths).items():
        if state.get(sub) is None:
            continue
        tracked, ignored_set = state[sub]
        for p in ps:
            shown = f"{sub}/{p}" if sub else p
            ignored = p in ignored_set
            untracked = os.path.exists(os.path.join(repo, shown)) and not any(t == p or t.startswith(p.rstrip("/") + "/") for t in tracked)
            if ignored:
                probs.append(f"Predicted path {shown} is ignored by git (the dev cannot commit it): drop it or plan it by absolute path outside the repo")
            elif untracked:
                probs.append(f"Predicted path {shown} exists but is untracked in git (a job worktree will not hold it): commit it first or drop it")
    return probs


def check_untracked(d, tid, repo, state=None) -> list[str]:
    """Problems for one task file: see untracked_problems(). STATE = git_state() over the whole stage (else computed here)."""
    return [f"{tid}: {m}" for m in untracked_problems(paths_in(read_text(os.path.join(d, tid + ".md"))), repo, state)]
