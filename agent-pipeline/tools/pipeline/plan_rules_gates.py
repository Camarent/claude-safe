"""Gate and path rules of plan_rules: task-number mentions and prereqs, docs wave and target, task size, protected gates, untracked Predicted paths."""

import fnmatch
import glob
import os
import re
import subprocess

from . import gitx
from .configuration import (
    DOC_PATHS,
    DOCS_WAVE_DIR,
    DOCS_WAVE_PREFIX,
    PIN_TESTS_NOT_SIZED,
    PREREQ_WARN_PREFIX,
    TASK_DIR_WEIGHT,
    TASK_FILES_FAIL,
)
from .plan_files import paths_in, task_type
from .plan_pins import pinning_tests
from .util import read_text
from .worktree import nested_repo_of, nested_repos

PROTECTED_AUDIT_RE = re.compile(r"(?im)^\W*protected gate\s+([\w .-]+?)[\s*]*:[\s*]*(.+)$")  # also `- **Protected gate x**: a, b` and `| protected gate z: q |`
TASK_MENTION_RE = re.compile(r"(?<![\w./-])task-(\d+)(?![\w/-])")  # a path part such as /x/task-1/repo (job worktree folder) is not a mention
OTHER_SCOPE_RE = re.compile(r"\btask-\d+\s+(?:of|in)\s+(?:phase|stage)\b", re.I)  # `task-3 of phase 01`: a task of another phase, not of this stage


def transitive_deps(ents, tid) -> set:
    """-> the ids TID depends on, directly or through other tasks."""
    by = {e["id"]: e for e in ents}
    seen: set = set()
    todo = list(by[tid]["depends"]) if tid in by else []
    while todo:
        t = todo.pop()
        if t not in seen:
            seen.add(t)
            todo += by[t]["depends"] if t in by else []
    return seen


_transitive_deps = transitive_deps  # the private name the other pipeline modules import


def check_unlisted_prereq(d, e, ents) -> list[str]:
    """`prereq:` warning (never fails a check): the task file names another task of the stage in the same wave or a later one that the task does not depend on, directly or through others. Tasks of one wave start together from the same base, so work the brief needs from such a task is not there; add it with `cs-plan edit-task --id N --depends M`, which moves the task to the wave after M (an earlier wave is merged before this task starts, so it needs no line)."""
    tid, wave = e["id"], e["wave"]
    by = {x["id"]: x for x in ents}
    body = re.split(r"(?m)^## ADDENDUM", read_text(os.path.join(d, tid + ".md")), maxsplit=1)[
        0
    ]  # a retry addendum is the lead's note of the moment, not the plan
    text = "\n".join(ln for ln in body.splitlines() if not ln.startswith(("#", "Wave:", "Pattern:", "Depends:")))
    named = {f"task-{n}" for n in TASK_MENTION_RE.findall(OTHER_SCOPE_RE.sub("", text))} - {tid}
    held = transitive_deps(ents, tid)
    late = sorted((t for t in named if t in by and by[t]["wave"] >= wave and t not in held), key=lambda t: int(t[5:]))
    return (
        [
            f"{PREREQ_WARN_PREFIX} {tid}: names {', '.join(late)} (same or later wave) but does not depend on it: if it needs that work, `cs-plan edit-task --id {tid[5:]} --depends {late[0][5:]}` (moves {tid} to the wave after it)"
        ]
        if late
        else []
    )


def _is_docs_path(path):
    return any(fnmatch.fnmatch(path, g) for g in (*DOC_PATHS, DOCS_WAVE_DIR + "*"))


def check_docs_wave(d, e, ents) -> list[str]:
    """`docs-wave:` error: every Predicted path of the task is a docs path (`*.md` or under `docs/`) and a code task of the same wave is not among its dependencies, direct or through others. The docs then run beside the code they describe and may read it before it lands; add the dependency with `cs-plan edit-task --id N --depends M`, which moves the docs task to the wave after M."""
    tid, wave = e["id"], e["wave"]
    own = paths_in(read_text(os.path.join(d, tid + ".md")))
    if not own or not all(_is_docs_path(p) for p in own):
        return []
    held = transitive_deps(ents, tid)
    code = sorted(
        (
            x["id"]
            for x in ents
            if x["wave"] == wave
            and x["id"] != tid
            and x["id"] not in held
            and any(not _is_docs_path(p) for p in paths_in(read_text(os.path.join(d, x["id"] + ".md"))))
        ),
        key=lambda t: int(t[5:]),
    )
    return (
        [
            f"{DOCS_WAVE_PREFIX} {tid}: all Predicted paths are docs but {', '.join(code)} (same wave, code) is not a dependency: if the docs need that work, `cs-plan edit-task --id {tid[5:]} --depends {code[0][5:]}` (moves {tid} to the wave after it)"
        ]
        if code
        else []
    )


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
        "flags: docs is set but there is no docs target: no `docs/` folder in the workspace and no `docs: <folder>` (or `docs: skip`) line in TASKS.md or PROGRESS.md"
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


def _covers(glob_, path):
    g = glob_.rstrip("/")
    return fnmatch.fnmatch(path, g) or path.startswith(g + "/") or fnmatch.fnmatch(os.path.basename(path), g)


def check_gate_mentions(d, tid, gates) -> list[str]:
    """`gate:` warnings (never fail a check) for one task: a Predicted path covered by a protected gate whose name the task text does not mention (the dev finds the insert-only gate only when the suite goes red)."""
    text = read_text(os.path.join(d, tid + ".md"))
    paths, probs = paths_in(text), []
    for name, globs in gates:
        hit = next((p for p in paths for g in globs if _covers(g, p)), None)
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
    repos = nested_repos(repo)
    for p in _repo_paths(paths):
        sub = nested_repo_of(p, repos)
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
