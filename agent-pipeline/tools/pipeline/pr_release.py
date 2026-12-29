"""Version bump and release of a stage branch: the release level, the bump commit, the release tag and the GitHub release."""

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import pr_base, pr_mode, release_changelog, release_files
from .configuration import GIT_NETWORK_TIMEOUT_S, MASTER_MERGED_STEP, PLAN_FILE, PROJECT_DEFAULTS, TASKS_FILE, WORK_DIR, release_branch
from .configuration.release import (
    PHASE_DIR,
    PHASE_SEGMENT,
    PR_TITLE_TEXT_RE,
    RELEASE_EXTRA_WORKFLOW,
    RELEASE_KEY,
    RELEASE_SCRIPT_KEY,
    RELEASE_TAG_PATTERN,
    RELEASE_VERSION_PLACEHOLDER,
    RELEASE_WORKFLOW_DIR,
    release_entries,
    tag_name,
    title_level,
)
from .plan_files import section_body

LEVELS = ("patch", "minor", "major")


def _explicit_level(a_dir, stage):
    """-> highest `release: patch|minor|major` level over the stage TASKS.md and, for a phase stage, every phase TASKS.md of its feature (owner's word at planning); None when no list names one."""
    work = os.path.join(a_dir, WORK_DIR)
    feature = stage.split("/phases/")[0]
    lists = [os.path.join(work, stage, TASKS_FILE)]
    pdir = os.path.join(work, feature, "phases")
    if os.path.isdir(pdir):
        lists += [os.path.join(pdir, n, TASKS_FILE) for n in sorted(os.listdir(pdir))]
    best = -1
    for tl in lists:
        text = Path(tl).read_text(encoding="utf-8") if os.path.isfile(tl) else ""
        for m in re.finditer(r"(?im)^\s*release\s*:\s*(patch|minor|major)\s*$", text):
            best = max(best, LEVELS.index(m[1].lower()))
    return LEVELS[best] if best >= 0 else None


def _release_level(a_dir, stage) -> str:
    """-> the `release:` level of the stage TASKS.md lists, default patch (script mode)."""
    return _explicit_level(a_dir, stage) or "patch"


def _is_generic(cfg) -> bool:
    """True when the project releases through its `release` section: a `release_script` wins when both are set."""
    return cfg.get(RELEASE_KEY) is not None and not cfg.get(RELEASE_SCRIPT_KEY)


def _due_level(a_dir, cfg, stage, br):
    """-> the bump level this stage releases at, or None when no release is due. Script mode: _release_level. Generic mode: the PR title type decides (None when not release-worthy); a TASKS.md `release:` line can only raise it."""
    if not _is_generic(cfg):
        return _release_level(a_dir, stage)
    level = title_level(cfg, pr_base.merge_title(a_dir, stage, br))
    if level is None:
        return None
    explicit = _explicit_level(a_dir, stage)
    if explicit is not None and LEVELS.index(explicit) > LEVELS.index(level):
        return explicit
    return level


def _no_release_note(a_dir, stage, br) -> str:
    """-> the note of a stage whose PR title type is not release-worthy."""
    title = pr_base.merge_title(a_dir, stage, br)
    kind = re.match(r"[a-z]+", title)
    return f"no release due: {kind[0] if kind else title} is not release-worthy"


def _goal_version(a_dir, stage) -> str:
    """-> X.Y.Z named as `vX.Y.Z` in the first lines of the feature Plan.md (the owner's release goal), or ''."""
    plan = os.path.join(a_dir, WORK_DIR, stage.split("/phases/")[0], PLAN_FILE)
    if not os.path.isfile(plan):
        return ""
    head = "\n".join(Path(plan).read_text(encoding="utf-8").splitlines()[:12])
    m = re.search(r"\bv(\d+\.\d+\.\d+)\b", head)
    return m[1] if m else ""


def version_key(v) -> tuple[int, ...]:
    return tuple(int(n) for n in v.split("."))


_PIN = re.compile(
    r'(\{[^}\n]*?\bpath\s*=\s*"([^"\n]+)"[^}\n]*?\bversion\s*=\s*)"[^"\n]*"|(\{[^}\n]*?\bversion\s*=\s*)"[^"\n]*"([^}\n]*?\bpath\s*=\s*"([^"\n]+)")'
)


def _uses_workspace_version(manifest) -> bool:
    if not os.path.isfile(manifest):
        return False
    try:
        data = tomllib.loads(Path(manifest).read_text(encoding="utf-8"))
    except (OSError, ValueError):  # unreadable or invalid TOML: not a workspace-version crate
        return False
    version = data.get("package", {}).get("version")
    return isinstance(version, dict) and version.get("workspace") is True


def _rewrite_pins(repo, cfg, new) -> list[str]:
    """-> repo-relative manifests changed: every `version = "X"` next to a `path =` dependency whose target crate uses the workspace version is set to NEW."""
    name = cfg.get("pin_manifest", PROJECT_DEFAULTS["pin_manifest"])
    if not name:
        return []
    out = []
    for rel in pr_base.git(repo, "ls-files", "--", name, f"*/{name}").stdout.split():
        path = os.path.join(repo, rel)
        base = os.path.dirname(path)

        def sub(m, base=base) -> str:
            tgt = m[2] or m[5]
            if not _uses_workspace_version(os.path.join(base, tgt, name)):
                return m[0]
            return f'{m[1]}"{new}"' if m[1] else f'{m[3]}"{new}"{m[4]}'

        text = Path(path).read_text(encoding="utf-8")
        fixed = _PIN.sub(sub, text)
        if fixed != text:
            Path(path).write_text(fixed, encoding="utf-8")
            out.append(rel)
    return out


def _bump(v, level) -> str:
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        raise pr_base.BlockedError(f"version {v!r} is not X.Y.Z: bump it by hand (or set flag no-release)")
    x, y, z = (int(n) for n in v.split("."))
    return f"{x + 1}.0.0" if level == "major" else f"{x}.{y + 1}.0" if level == "minor" else f"{x}.{y}.{z + 1}"


def _generic_hook(repo, cfg, cmd, *args):
    """-> the stdout shape of the `release_script` for `current [REF]` and `set OLD NEW ENTRY`, served by release_files from the `release` section."""
    if cmd == "current":
        return release_files.current(repo, cfg, args[0] if args else None)
    if cmd == "set":
        return "\n".join(release_files.set_version(repo, cfg, args[0], args[1]))
    raise pr_base.BlockedError(f"release hook {cmd!r} is not known: the `release` section serves current and set")


def _hook(repo, cfg, *args) -> str:
    """-> stdout of the project's `release_script` (pipeline.json, relative to the repo) run with ARGS; BLOCKED when it is missing or fails. Generic mode (no release_script): served from the `release` section."""
    if _is_generic(cfg):
        return _generic_hook(repo, cfg, *args)
    rs = cfg.get("release_script")
    path = os.path.join(repo, rs) if rs else ""
    if not rs or not os.path.isfile(path):
        raise pr_base.BlockedError(f"release_script {rs!r} is not a file in {repo}: fix pipeline.json or set flag no-release")
    r = pr_base.run(["bash", path, *args], repo, 120)
    if r.returncode:
        raise pr_base.BlockedError(f"release_script {' '.join(args[:1])} failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout.strip()


def _plan_bump(a_dir, stage, base, cur, level) -> tuple[str, str, str]:
    """-> (old, new, how) for a fresh bump. BASE is the release head version read at release time, CUR the version the stage branch holds (old, the one the files hold). The new version counts from the higher of the two, so a stage planned earlier never reuses a version the release head already took. how is '' when the files already sit at the Plan.md goal (new = goal)."""
    goal = _goal_version(a_dir, stage)
    if goal and version_key(goal) > version_key(base) and cur == goal:
        return cur, goal, ""
    top = max(base, cur, key=version_key)
    if goal and version_key(goal) > version_key(top):
        return cur, goal, "goal bump"
    return cur, _bump(top, level), f"{level} bump"


def _release_ref(repo, cfg) -> str:
    """-> the ref to compare against: origin/<release branch> after a fresh fetch, else the local branch."""
    rname = release_branch(repo, cfg)
    if pr_base.git(repo, "remote", "get-url", "origin").returncode == 0:  # read the release head as origin has it now
        f = pr_base.git(repo, "-c", pr_mode.GH_CRED, "fetch", "-q", "origin", rname, timeout=GIT_NETWORK_TIMEOUT_S)
        if f.returncode:
            raise pr_base.BlockedError(f"fetch of origin/{rname} failed: {(f.stderr or f.stdout).strip()[-200:]}")
    rel = f"origin/{rname}"
    if pr_base.git(repo, "rev-parse", "--verify", "-q", f"{rel}^{{commit}}").returncode:  # local-only repo: no remote ref, use the local release branch
        rel = rname
    return rel


def _bump_guard(repo, cfg, br):
    """-> the note when the stage branch adds nothing to the release branch, else None. Raises Blocked when the repo is off the stage branch or has uncommitted changes."""
    if pr_base.git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() != br:
        raise pr_base.BlockedError(f"{repo} is not on {br}: check out the stage branch, then retry version-bump")
    if pr_base.landed(repo, release_branch(repo, cfg), br, False) == "":
        return f"{br} adds nothing to {release_branch(repo, cfg)}: no version bump"
    if pr_base.git(repo, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise pr_base.BlockedError(f"{repo} has uncommitted changes: commit or stash them, then retry version-bump")
    return None


def _base_version(repo, cfg, rel, br):
    """-> the version the release head REL holds. When its version files disagree but the stage head BR's agree, the stage head version: the bump counts from it. Blocked when BR disagrees too."""
    try:
        return _hook(repo, cfg, "current", rel)
    except release_files.VersionsDisagreeError:
        return _hook(repo, cfg, "current", br)


def version_bump(a_dir, repo, cfg, stage, br) -> str:
    """-> note. Bumps the version on the stage branch (last phase only, before the PR is marked ready) through the project's `release_script`: `current [REF]` and `set OLD NEW ENTRY`. Re-running completes a partial bump in a follow-up commit."""
    level = _due_level(a_dir, cfg, stage, br)
    if level is None:
        return _no_release_note(a_dir, stage, br)
    note = _bump_guard(repo, cfg, br)
    if note is not None:
        return note
    rel = _release_ref(repo, cfg)
    base = _base_version(repo, cfg, rel, br)
    subject = pr_base.git(repo, "log", "--grep", r"^chore(release): v[0-9]", "--format=%s", "-1", f"{rel}..{br}").stdout.strip()
    have = bool(subject)
    done = re.match(r"chore\(release\): v(\d+\.\d+\.\d+)", subject)
    if done and version_key(done[1]) > version_key(base):
        # a bump commit sits ahead of the head: complete to its version. The working tree may disagree (a partial bump left a file at OLD), so it is not read here.
        old, new, how = base, done[1], "completed"
    else:
        cur = _hook(repo, cfg, "current")
        old, new, how = _plan_bump(a_dir, stage, base, cur, level)
        if not how:
            return f"version files already at the goal v{new}: no second bump"
    return _write_bump(repo, cfg, a_dir, stage, br, _Bump(old, new, how, have, rel))


def _deploy_lines(repo, cfg, rel) -> list[str]:
    """-> one `deploy-keys:` line per host template that gains keys over REL: each new key needs a deploy-side step."""
    return [f"deploy-keys: {path}: {', '.join(keys)}" for path, keys in release_files.new_template_keys(repo, cfg, rel).items()]


@dataclass(frozen=True)
class _Bump:
    """One version bump of a release: the old and new version, `how` the bump is made (the note word),
    `have` a bump commit already sits on the branch, `rel` the release ref."""

    old: str
    new: str
    how: str
    have: bool
    rel: str


def _write_bump(repo, cfg, a_dir, stage, br, bump: _Bump):
    """-> note. Runs the `set` hook and the pin rewrite, then commits the version files; the note adds the `deploy-keys:` lines, computed before the commit so a Blocked template leaves no bump commit."""
    old, new, how, have, rel = bump.old, bump.new, bump.how, bump.have, bump.rel
    entry = _changelog_entry(repo, cfg, a_dir, stage, new)  # before any file is written: a Blocked leaves the tree as it was
    files = [f for f in _hook(repo, cfg, "set", old, new, pr_base.merge_title(a_dir, stage, br)).splitlines() if f]
    files += [f for f in _rewrite_pins(repo, cfg, new) if f not in files]
    if entry:
        Path(repo, entry[0]).write_text(entry[1], encoding="utf-8")
        files += [f for f in [entry[0]] if f not in files]
    if not files:
        return f"version files already at v{new}"
    deploy = _deploy_lines(repo, cfg, rel)
    pr_base.git(repo, "add", "--", *files)
    r = pr_base.git(repo, "commit", "-m", f"chore(release): v{new}" + (" (complete version files)" if have else ""))
    if r.returncode:
        raise pr_base.BlockedError(f"bump commit failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return "\n".join([f"{how} v{old} -> v{new} ({', '.join(files)})", *deploy])


def _changelog_name(cfg) -> str:
    """-> the repo-relative changelog file: the project's changelog_file setting, else the default."""
    return cfg.get("changelog_file", PROJECT_DEFAULTS["changelog_file"])


def _task_lists(a_dir, stage) -> list[Path]:
    """-> the task lists whose `pr-title:` lines are the release text of STAGE: its own,
    and for a phase stage (FEATURE/phases/NN) every phase's and the feature's."""
    root = Path(a_dir, WORK_DIR)
    feature = stage.split(PHASE_SEGMENT)[0]
    lists = [root / stage / TASKS_FILE]
    if feature != stage:
        lists += sorted((root / feature / PHASE_DIR).glob(f"*/{TASKS_FILE}"))
        lists.append(root / feature / TASKS_FILE)
    return lists


def _pr_titles(a_dir, stage) -> list[str]:
    """-> the `pr-title:` texts of the task lists of STAGE (_task_lists), each text once, first seen first. Commit subjects are never read."""
    titles: list[str] = []
    for tl in _task_lists(a_dir, stage):
        if tl.is_file():
            titles += PR_TITLE_TEXT_RE.findall(tl.read_text(encoding="utf-8"))
    return list(dict.fromkeys(titles))


def _stage_names(stage) -> tuple[str, ...]:
    """-> the feature and stage folder names of STAGE: removed from the changelog text."""
    return tuple(part for part in stage.split("/") if part and part != PHASE_DIR)


def _changelog_entry(repo, cfg, a_dir, stage, new) -> tuple[str, str] | None:
    """-> (the changelog file, its text with the `## [NEW]` section from the pr-title texts), or None.

    None when the file is not kept here (not generic mode, no file) or it has a section for NEW already.
    Generic mode only: a `release_script` project (the private-name project) keeps its own entry.
    Raises Blocked when no pr-title text is usable: nothing is written then."""
    name = _changelog_name(cfg)
    path = Path(repo, name)
    if not _is_generic(cfg) or not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    if release_changelog.has_section(text, new):
        return None
    titles, names = _pr_titles(a_dir, stage), _stage_names(stage)
    if not release_changelog.has_text(titles, names):
        raise pr_base.BlockedError(f"no usable pr-title for the {name} entry: add `pr-title: <type>(<area>): <what>` to {_task_lists(a_dir, stage)[0]}")
    new_text = release_changelog.insert(text, release_changelog.section(titles, new, names=names), new)
    return None if new_text is None else (name, new_text)


_SEMVER = r"\d+\.\d+\.\d+"


def _already_released(repo, cfg, rel, br) -> str | None:
    """-> the no-release note when nothing of the stage landed and the release head is already tagged, else None."""
    if pr_base.landed(repo, rel, br, False) != "":  # nothing of this stage landed: release only if the release branch head has no tag yet
        return None
    cur = _hook(repo, cfg, "current", rel)
    if re.fullmatch(_SEMVER, cur) and pr_base.git(repo, "rev-parse", "-q", "--verify", f"refs/tags/{tag_name(cfg, cur)}").returncode == 0:
        return f"{br} adds nothing to {rel} and v{cur} is already tagged: no release"
    return None


def _merged_sha(repo, br, rel) -> str:
    """-> the squash SHA of the merged PR of br, fetched when it is not local."""
    sha = (pr_base.view(repo, br, "mergeCommit") or {}).get("oid")
    if pr_base.view(repo, br, "state") != "MERGED" or not sha:
        raise pr_base.BlockedError(f"the PR of {br} is not MERGED: finish {MASTER_MERGED_STEP} first")
    if pr_base.git(repo, "cat-file", "-e", f"{sha}^{{commit}}").returncode:  # the squash was made on GitHub: fetch it before tagging
        f = pr_base.git(repo, "-c", pr_mode.GH_CRED, "fetch", "-q", "origin", rel, timeout=GIT_NETWORK_TIMEOUT_S)
        if f.returncode:
            raise pr_base.BlockedError(f"fetch of origin/{rel} failed, the merge commit {sha[:8]} is not local: {(f.stderr or f.stdout).strip()[-200:]}")
    return sha


def _ensure_tag(repo, tag, sha) -> None:
    """Create the annotated tag on sha; an existing tag on another commit blocks."""
    if pr_base.git(repo, "rev-parse", "-q", "--verify", f"refs/tags/{tag}").returncode == 0:
        if pr_base.git(repo, "rev-parse", f"{tag}^{{commit}}").stdout.strip() != sha:
            raise pr_base.BlockedError(f"tag {tag} already exists on another commit: resolve by hand, then skip release")
        return
    t = pr_base.git(repo, "tag", "-a", tag, sha, "-m", tag)
    if t.returncode:
        raise pr_base.BlockedError(f"git tag failed: {(t.stderr or t.stdout).strip()[-300:]}")


def _extra_workflow(cfg) -> str:
    """-> the `release.extra_workflow` file name in generic mode, '' otherwise (no section, a release_script project, or none set)."""
    entries = release_entries(cfg) if _is_generic(cfg) else None
    return entries[RELEASE_EXTRA_WORKFLOW] if entries else ""


def _previous_tag(repo, cfg, tag, ver):
    """-> the newest existing tag matching tag_pattern below VER, other than TAG, or None for the first release. Git's version:refname sort puts v0.10.0 after v0.9.0."""
    entries = release_entries(cfg) if _is_generic(cfg) else None
    if not entries:
        return None  # a release_script project (the private-name project) keeps its notes as they were
    head, _, tail = entries[RELEASE_TAG_PATTERN].partition(RELEASE_VERSION_PLACEHOLDER)
    shape = re.compile(re.escape(head) + "(" + _SEMVER + ")" + re.escape(tail))
    want = tuple(int(p) for p in ver.split("."))
    listed = pr_base.git(repo, "tag", "--list", f"{head}*{tail}", "--sort=-version:refname").stdout.split()
    for t in listed:
        m = shape.fullmatch(t)
        if m and t != tag and tuple(int(p) for p in m.group(1).split(".")) < want:
            return t
    return None


def _github_release(repo, cfg, tag, ver, sha) -> str:
    """Push the tag and create the GitHub release -> note. Notes: the CHANGELOG section of VER when there is one, else the notes GitHub generates from the merged PRs since the previous tag."""
    p = pr_base.git(repo, "-c", pr_mode.GH_CRED, "push", "origin", tag, timeout=GIT_NETWORK_TIMEOUT_S)
    if p.returncode:
        raise pr_base.BlockedError(f"push of {tag} failed: {(p.stderr or p.stdout).strip()[-300:]}")
    cl = Path(repo, _changelog_name(cfg))
    body = ""
    if cl.is_file():
        body = (section_body(cl.read_text(encoding="utf-8"), lambda ln: ln.startswith(f"## [{ver}]"), "## [") or "").strip()
    if body:
        notes = ["--notes", body]
    else:
        prev = _previous_tag(repo, cfg, tag, ver)
        notes = ["--generate-notes", *(["--notes-start-tag", prev] if prev else [])]
    args = ["gh", "release", "create", tag, "--verify-tag", "--title", tag, *notes]
    if pr_base.run(["gh", "release", "view", tag], repo).returncode == 0:
        return f"tagged {tag} on {sha[:8]}; release already exists"
    r = pr_base.run(args, repo, 300)
    if r.returncode:
        raise pr_base.BlockedError(f"gh release create failed: {(r.stderr or r.stdout).strip()[-300:]}")
    workflow = _extra_workflow(cfg)
    return f"released {tag} on {sha[:8]}" + (f"; the tag push starts {RELEASE_WORKFLOW_DIR}/{workflow}" if workflow else "")


def release(a_dir, repo, cfg, stage, br, pr) -> str:
    """-> note. Tags the landed commit vX.Y.Z (the squash SHA of the merged PR; the release branch head for a local repo), pushes the tag and creates the GitHub release."""
    if _due_level(a_dir, cfg, stage, br) is None:
        return _no_release_note(a_dir, stage, br)
    rel = release_branch(repo, cfg)
    if note := _already_released(repo, cfg, rel, br):
        return note
    sha = _merged_sha(repo, br, rel) if pr else pr_base.git(repo, "rev-parse", rel).stdout.strip()
    ver = _hook(repo, cfg, "current", sha)  # the version the landed commit holds
    if not re.fullmatch(_SEMVER, ver):
        raise pr_base.BlockedError(f"release_script current {sha[:8]} printed {ver!r}, not X.Y.Z")
    workflow = _extra_workflow(cfg)
    if workflow and pr_base.git(repo, "cat-file", "-e", f"{sha}:{RELEASE_WORKFLOW_DIR}/{workflow}").returncode:
        raise pr_base.BlockedError(
            f"release.{RELEASE_EXTRA_WORKFLOW} {workflow!r}: {RELEASE_WORKFLOW_DIR}/{workflow} is not a tracked file at {sha[:8]}: "
            "add the workflow to the repo or clear extra_workflow, then retry"
        )
    tag = tag_name(cfg, ver)
    _ensure_tag(repo, tag, sha)
    if not pr:
        return f"tagged {tag} on {sha[:8]} (local-only repo, no release)"
    return _github_release(repo, cfg, tag, ver, sha)
