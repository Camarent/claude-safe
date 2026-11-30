"""pr_findings_audit: the open alerts of the stage's changed files, written as a markdown list for audit-sec. Informational input, not a gate: it never blocks. Best effort: no PR, no GitHub origin or a read error writes a file that says so and exits 0.

    main(["--dir", WORKSPACE, "--stage", S, "--name", NAME, "--out", FILE])

The changed files are `git diff --name-only <base>...<head>` of the stage PR; an alert counts when its path is one of them, new or old."""

import argparse
import json
import os

from . import pr_base, pr_findings, pr_mode
from .configuration import project, repo_path
from .configuration.gitbranch import work_branch
from .util import add_common_args

HEADER = "informational input, not a gate"
NO_ALERTS = "- none: no open alert on the changed files"


def _pr_info(repo, br):
    """-> (number, base ref, createdAt) of the PR of branch BR, None when it has none. Raises pr_base.Blocked or ValueError on a bad reply."""
    r = pr_base._run(["gh", "pr", "view", br, "--json", "number,baseRefName,createdAt"], repo)
    if r.returncode:
        return None
    info = json.loads(r.stdout or "{}")
    return info["number"], info["baseRefName"], info.get("createdAt") or ""


def _changed(repo, base, br) -> set:
    """-> the paths `git diff --name-only <base>...<head>` names; pr_base.Blocked when git fails."""
    r = pr_base._git(repo, "diff", "--name-only", f"{base}...{br}")
    if r.returncode:
        raise pr_base.Blocked(f"git diff {base}...{br} failed: {(r.stderr or '').strip()[-300:]}")
    return {x for x in r.stdout.splitlines() if x}


def _alert_lines(dir_, name) -> list:
    repo = repo_path(dir_)
    br = work_branch(project(dir_), name)
    if not pr_mode.origin_parts(repo)[1]:
        return ["- no GitHub remote: no alert list"]
    info = _pr_info(repo, br)
    if info is None:
        return [f"- no PR for `{br}`: no alert list"]
    number, base, created = info
    changed = _changed(repo, base, br)
    notes: list[str] = []
    found = pr_findings.pr_alerts(repo, number, base, created, say=notes.append)
    lines = [f"- note: {n}" for n in notes]
    hits = [a for a in found["new"] + found["old"] if a.path in changed]
    for a in hits:
        loc = f"{a.path}:{a.line}" if a.line else a.path
        lines.append(f"- {a.kind} {a.rule} {a.severity} {loc} {a.url}")
    return lines or [NO_ALERTS]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    add_common_args(ap, stage=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        lines = _alert_lines(a.dir, a.name)
    except (pr_base.Blocked, ValueError, KeyError, TypeError) as e:
        lines = [f"- read error, no alert list: {e}"]
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write("\n".join([f"# {HEADER}", "", f"## Open alerts of the changed files, stage {a.stage}", "", *lines]) + "\n")
    return 0
