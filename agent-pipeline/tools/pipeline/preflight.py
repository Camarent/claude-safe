"""Env preflight for a stage: the `Needs:` and `Mode:` lines of the task files, probed once each before the stage runs.
`needs_lines` and `mode_lines` parse a task text. `run` probes every need (binary on PATH, repo file, gh token scope) and
the scratch TMPDIR length, and writes ALL problems to one BLOCKED.md in the stage dir. A probe that cannot tell (gh missing,
gh failing, a fine-grained token with no X-OAuth-Scopes header) is unverifiable and never a problem. Probes take injectable
runner/which/env, so tests use fakes and touch no network."""

import glob
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence

from .configuration import (
    BLOCKED_FILE as BLOCKED_FILE,  # explicit re-export: the shared-constants test pins this module's name to configuration
)
from .configuration import (
    GATE_PROJECT_FILES,
    GATE_SMOKE_ARGV,
    GIT_TIMEOUT_S,
    GUARD_COMMANDS,
    GUARD_INSTALL_FIX,
    QRUN_TMP_BASE,
    QRUN_TMP_MAX_PATH,
    QRUN_TMP_PREFIX,
    TMP_MIN_FREE_MB,
)
from .entry import write_blocked
from .plan_files import MODE_RE

BYTES_PER_MB = 1024 * 1024  # unit conversion: bytes in one MB of disk space

NEEDS_RE = re.compile(r"^Needs:[ \t]*(.+?)[ \t]*$", re.M)
TASK_GLOB = "task-*.md"
GH_TOOL = "gh"
GH_SCOPE_ARGV = (GH_TOOL, "api", "-i", "/user")
SCOPE_HEADER = "x-oauth-scopes"
MKTEMP_SUFFIX_LEN = 8  # tempfile.mkdtemp appends 8 random characters to the prefix
TMP_FIX = "export QRUN_TMP_BASE=/tmp"


def needs_lines(task_text: str) -> list[tuple[str, str]]:
    """Task text -> [(kind, value)] from each `Needs: bin:<name>, file:<repo-path>, scope:<gh scope>` line, in order."""
    out = []
    for m in NEEDS_RE.finditer(task_text):
        for item in m.group(1).split(","):
            kind, sep, value = item.strip().partition(":")
            if sep and kind in ("bin", "file", "scope") and value:
                out.append((kind, value))
    return out


def mode_lines(task_text: str) -> list[tuple[str, str]]:
    """Task text -> [(repo-path, mode)] from each `Mode: <repo-path> 755` line, in order."""
    return [(m.group(1), m.group(2)) for m in MODE_RE.finditer(task_text)]


def _default_runner(argv):
    """argv -> (returncode, stdout); a missing program or a timeout is (None, '')."""
    try:
        r = subprocess.run(list(argv), capture_output=True, text=True, timeout=GIT_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError):
        return None, ""
    return r.returncode, r.stdout


def _scope_problem(scope, runner, which):
    """gh token scope probe -> None when the scope is granted or cannot be verified, else a problem tuple."""
    if which(GH_TOOL) is None:
        return None  # gh missing: unverifiable
    rc, out = runner(GH_SCOPE_ARGV)
    if rc != 0:
        return None  # gh failing: unverifiable
    for line in out.splitlines():
        name, sep, value = line.partition(":")
        if sep and name.strip().lower() == SCOPE_HEADER:
            granted = {s.strip() for s in value.split(",") if s.strip()}
            if scope in granted:
                return None
            return (f"gh token lacks scope {scope}", f"gh auth refresh -s {scope}")
    return None  # no X-OAuth-Scopes header: a fine-grained token, scope unverifiable


def _tmp_problem(env):
    """Scratch TMPDIR probe: the path qrun would create under QRUN_TMP_BASE longer than QRUN_TMP_MAX_PATH -> problem tuple."""
    base = env.get("QRUN_TMP_BASE", QRUN_TMP_BASE)
    sample = os.path.join(base, QRUN_TMP_PREFIX + "x" * MKTEMP_SUFFIX_LEN)
    if len(sample) > QRUN_TMP_MAX_PATH:
        return (f"scratch TMPDIR {sample} is {len(sample)} bytes, over {QRUN_TMP_MAX_PATH}", TMP_FIX)
    return None


def _free_bytes(path: str) -> int:
    """Free bytes on the volume holding PATH (the real probe; tests pass a fake)."""
    return shutil.disk_usage(path).free


def _free_space_problems(env: Mapping[str, str], free_bytes: Callable[[str], int]) -> list[tuple[str, str]]:
    """Temp volumes (QRUN_TMP_BASE, system temp dir) with less than TMP_MIN_FREE_MB free -> [(message, fix)].
    A volume whose free space cannot be read is unverifiable and never a problem."""
    base = env.get("QRUN_TMP_BASE", QRUN_TMP_BASE)
    problems = []
    for path in dict.fromkeys((base, tempfile.gettempdir())):
        try:
            free_mb = free_bytes(path) // BYTES_PER_MB
        except OSError:
            continue  # unreadable volume: unverifiable
        if free_mb < TMP_MIN_FREE_MB:
            problems.append(
                (
                    f"temp volume {path} has {free_mb} MB free, under {TMP_MIN_FREE_MB} MB",
                    "free disk space on that volume or set QRUN_TMP_BASE to a roomier one",
                )
            )
    return problems


def _probe_need(kind, value, repo, runner, which):
    """One need -> problem tuple (message, fix) or None."""
    if kind == "bin":
        if which(value) is None:
            return (f"binary not on PATH: {value}", f"install {value} and put it on PATH")
        return None
    if kind == "file":
        if not os.path.exists(os.path.join(repo, value)):
            return (f"file missing in repo: {value}", f"create {value} in {repo}")
        return None
    return _scope_problem(value, runner, which)


def has_project_file(repo) -> bool:
    """-> True when REPO holds one of GATE_PROJECT_FILES, i.e. it is a Python project that has a gate env to smoke."""
    return any(os.path.isfile(os.path.join(repo, name)) for name in GATE_PROJECT_FILES)


def _smoke_problem(module, repo, runner):
    """Gate-env import smoke for one module -> None when it imports, else a problem tuple naming the module."""
    argv = [part.format(repo=repo, module=module) for part in GATE_SMOKE_ARGV]
    rc, _ = runner(argv)
    if rc == 0:
        return None
    fix = f"install {module} into the gate env (uv sync in {repo}); a repo without {' or '.join(GATE_PROJECT_FILES)} needs no gate env"
    return (f"gate module not importable: {module}", fix)


def _guard_problem(name, which):
    """Hook guard name -> None when it is on PATH (the hook's own `command -v` checks PATH only), else a problem tuple."""
    if which(name) is not None:
        return None
    return (f"guard not on PATH: {name}", GUARD_INSTALL_FIX)


def _stage_needs(stage_dir: str) -> list[tuple[str, str]]:
    """Needs of every task-*.md in stage_dir, each (kind, value) once, in first-seen order."""
    needs: list[tuple[str, str]] = []
    for path in sorted(glob.glob(os.path.join(stage_dir, TASK_GLOB))):
        with open(path, encoding="utf-8") as fh:
            needs.extend(needs_lines(fh.read()))
    return list(dict.fromkeys(needs))


def _probe_all(
    needs: Sequence[tuple[str, str]],
    repo: str,
    runner: Callable[[Sequence[str]], tuple[int | None, str]],
    which: Callable[[str], str | None],
    env: Mapping[str, str],
    smoke: Sequence[str],
    free_bytes: Callable[[str], int],
) -> list[tuple[str, str]]:
    """Every probe -> [(message, fix)]: needs, hook guards, gate-env import smoke of each `smoke` module, scratch TMPDIR, temp free space."""
    problems = [p for p in (_probe_need(k, v, repo, runner, which) for k, v in needs) if p]
    problems += [p for p in (_guard_problem(g, which) for g in GUARD_COMMANDS) if p]
    problems += [p for p in (_smoke_problem(m, repo, runner) for m in smoke) if p]
    tmp = _tmp_problem(env)
    if tmp:
        problems.append(tmp)
    problems += _free_space_problems(env, free_bytes)
    return problems


def run(
    repo: str,
    stage_dir: str,
    runner: Callable[[Sequence[str]], tuple[int | None, str]] = _default_runner,
    which: Callable[[str], str | None] = shutil.which,
    env: Mapping[str, str] | None = None,
    smoke: Sequence[str] = (),
    free_bytes: Callable[[str], int] = _free_bytes,
) -> list[tuple[str, str]]:
    """Probe the stage's needs, the gate-env import smoke of each `smoke` module, the scratch TMPDIR and the temp volumes' free space -> [(message, fix)];
    writes all of them to stage_dir/BLOCKED.md. Needs come from every task-*.md in stage_dir, each probed once. No problems: no file written."""
    env = os.environ if env is None else env
    problems = _probe_all(_stage_needs(stage_dir), repo, runner, which, env, smoke, free_bytes)
    if problems:
        body = "".join(f"- {msg}\n  fix: {fix}\n" for msg, fix in problems)
        write_blocked(stage_dir, "# Env preflight: blocked\n\n" + body)
    return problems
