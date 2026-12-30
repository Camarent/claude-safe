"""Git and gh helpers shared by pr_ops.py and pr_release.py: the BlockedError exception, the command runners, the PR read and the squash title. A leaf: pr_ops and pr_release both import it, neither imports the other."""

import json
import os
import re
import subprocess
from pathlib import Path

from . import gitx, pr_mode
from .configuration import GIT_LONG_TIMEOUT_S, GIT_REMOTE, GIT_SAFE_ENV, MASTER_MERGED_STEP, PHASE_DIR, PHASE_SEGMENT, PR_TITLE_TEXT_RE, TASKS_FILE, WORK_DIR
from .configuration.pr_gates import GH_API_METHOD_FLAGS, GH_API_QUERY_FLAGS, GH_API_WRITE_FLAGS, GH_READ_RETRIES, GH_READ_VERBS, GH_TRANSIENT_MARKERS


class BlockedError(Exception):
    pass


def json_pages(text, fail):
    """-> the JSON documents of a `gh api --paginate` output (one document per page, concatenated; [] when empty); `fail()` gives the error to raise when a page is not JSON."""
    dec = json.JSONDecoder()
    docs, i, text = [], 0, (text or "").strip()
    while i < len(text):
        try:
            doc, i = dec.raw_decode(text, i)
        except ValueError:
            raise fail() from None
        docs.append(doc)
        while i < len(text) and text[i].isspace():
            i += 1
    return docs


def _is_read(args):
    """-> True for a gh call that makes no write, the only calls run() retries: `gh pr|run|repo|release view|list`, or a `gh api`
    call with no method, field or input flag, or with an explicit GET whose field flags are query parameters."""
    if args[:1] != ["gh"]:
        return False
    if args[1:2] != ["api"]:
        return any(args[2:3] == [verb] for verb in GH_READ_VERBS)
    methods, flags, it = [], [], iter(args[2:])
    for a in it:
        if a in GH_API_METHOD_FLAGS:
            methods.append(next(it, ""))
        elif a.startswith(GH_API_METHOD_FLAGS):  # -XGET or --method=GET
            methods.append(a.split("=", 1)[-1] if a.startswith("--method") else a[2:])
        else:
            flags.append(a)
    if any(m.upper() != "GET" for m in methods):
        return False
    if methods:
        flags = [a for a in flags if not a.startswith(GH_API_QUERY_FLAGS)]
    return not any(a.startswith(GH_API_WRITE_FLAGS) for a in flags)


def _is_transient(r):
    """-> True when a failed call's output names a transient network failure (GH_TRANSIENT_MARKERS)."""
    text = f"{r.stderr or ''} {r.stdout or ''}".lower()
    return r.returncode != 0 and any(m in text for m in GH_TRANSIENT_MARKERS)


def _call(args, cwd, timeout, env):
    try:
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env or {**os.environ, **GIT_SAFE_ENV}, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as e:
        raise BlockedError(f"{' '.join(args[:4])} timed out after {timeout}s") from e
    except OSError as e:
        raise BlockedError(f"{args[0]}: {e}") from e


def run(args, cwd, timeout=GIT_LONG_TIMEOUT_S, env=None):
    if args[:2] == ["gh", "pr"] and (slug := pr_mode.origin_parts(cwd)[1]):  # a fork's origin: name the repo, never let gh pick the upstream
        args = [*args[:3], "--repo", slug, *args[3:]]
    r = _call(args, cwd, timeout, env)
    if _is_read(args):
        for _ in range(GH_READ_RETRIES):  # a read that failed on a network blip is tried again; the last result is returned
            if not _is_transient(r):
                break
            r = _call(args, cwd, timeout, env)
    return r


def git(repo, *args, timeout=GIT_LONG_TIMEOUT_S):
    try:
        return gitx.run(repo, *args, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise BlockedError(f"{' '.join(['git', *args][:4])} timed out after {timeout}s") from e
    except OSError as e:
        raise BlockedError(f"git: {e}") from e


def view(repo, br, field):
    """-> the value of `gh pr view --json FIELD`, None when unknown."""
    try:
        r = run(["gh", "pr", "view", br, "--json", field], repo)
    except BlockedError:  # no gh binary or it hangs: no PR
        return None
    try:
        return json.loads(r.stdout or "{}").get(field) if r.returncode == 0 else None
    except (ValueError, AttributeError):
        return None


def adds_nothing(repo, ref, br):
    """-> True when stage branch BR adds no content to REF (an existing ref): its diff is empty, its commits are all
    in REF by cherry-pick, or a clean merge leaves REF's tree unchanged (a squash of several commits after REF moved on)."""
    if git(repo, "diff", "--quiet", ref, br).returncode == 0:
        return True
    cherry = git(repo, "cherry", ref, br)
    if cherry.returncode == 0 and not any(x.startswith("+") for x in cherry.stdout.splitlines()):
        return True
    merged = git(repo, "merge-tree", "--write-tree", ref, br)
    return merged.returncode == 0 and merged.stdout.split()[:1] == [git(repo, "rev-parse", f"{ref}^{{tree}}").stdout.strip()]


def landed(repo, rel, br, pr=True):
    """-> '' when the stage branch is safe to delete (PR merged, or it adds nothing to the release branch), else the reason it is not."""
    if pr and view(repo, br, "state") == "MERGED":
        return ""
    for ref in (rel, f"{GIT_REMOTE}/{rel}"):
        if git(repo, "rev-parse", "--verify", "-q", ref).returncode:
            continue
        if adds_nothing(repo, ref, br):
            return ""
    return f"{br} has work that is not in {rel} and its PR is not MERGED; merge it first, then skip {MASTER_MERGED_STEP} again"


TITLE_TYPE_RANK = ("feat", "fix", "perf")  # the commit types a release is cut for, the one that raises the version most first
TITLE_RE = re.compile(r"^[a-z]+(\([\w./-]+\))?!?: \S.{0,100}$")


def task_lists(a_dir, stage) -> list[Path]:
    """-> the task lists whose `pr-title:` lines are the release text of STAGE: its own,
    and for a phase stage (FEATURE/phases/NN) every phase's and the feature's."""
    root = Path(a_dir, WORK_DIR)
    feature = stage.split(PHASE_SEGMENT)[0]
    lists = [root / stage / TASKS_FILE]
    if feature != stage:
        lists += sorted((root / feature / PHASE_DIR).glob(f"*/{TASKS_FILE}"))
        lists.append(root / feature / TASKS_FILE)
    return lists


def _title_rank(title) -> int:
    """-> how much of a release a conventional TITLE asks for, 0 = the most: a breaking change, then the types of TITLE_TYPE_RANK, then any other type."""
    head = title.split(":", 1)[0]
    kind = re.split(r"[(!]", head, maxsplit=1)[0]
    return 0 if head.endswith("!") else 1 + (TITLE_TYPE_RANK.index(kind) if kind in TITLE_TYPE_RANK else len(TITLE_TYPE_RANK))


def _planned_title(a_dir, stage) -> str:
    """-> the planned `pr-title:` of the feature of a phase STAGE: the title of the feature's own TASKS.md, else the phase title of the highest rank
    (the first of equals), so a `chore` phase never hides a `fix`. "" for a plain stage and when no usable title is planned."""
    lists = task_lists(a_dir, stage)
    if len(lists) == 1:
        return ""
    *phases, feature = [
        [t.strip() for t in PR_TITLE_TEXT_RE.findall(p.read_text(encoding="utf-8")) if TITLE_RE.match(t.strip())] if p.is_file() else [] for p in lists
    ]
    titles = feature or [t for found in phases for t in found]
    return min(titles, key=_title_rank, default="")


def merge_title(a_dir, stage, br):
    """-> the squash commit title: the `pr-title:` line of the stage TASKS.md when it is `<type>(<area>): <what>`. A phase stage without one
    (the finish phase lands the feature and plans no title) takes the planned title of its feature (_planned_title); else `chore(<stage>): <goal>`."""
    tl = os.path.join(a_dir, WORK_DIR, stage, TASKS_FILE)
    text = Path(tl).read_text(encoding="utf-8") if os.path.isfile(tl) else ""
    own = PR_TITLE_TEXT_RE.search(text)
    if own and TITLE_RE.match(own[1].strip()):
        return own[1].strip()
    if title := _planned_title(a_dir, stage):
        return title
    g = re.search(r"(?im)^goal:\s*(.+)$", text)
    goal = re.sub(r"\s+", " ", g[1]).strip(" .")[:80] if g else stage
    return f"chore({stage.split('/phases/')[0].split('/')[-1]}): {goal[:1].lower() + goal[1:]}"
