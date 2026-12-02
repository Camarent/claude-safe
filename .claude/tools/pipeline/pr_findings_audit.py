"""pr_findings_audit: the open alerts of the stage's changed files, written as a markdown list for audit-sec. Informational input, not a gate: it never blocks. Best effort: no PR, no GitHub origin or a read error writes a file that says so and exits 0.

    main(["--dir", WORKSPACE, "--stage", S, "--name", NAME, "--out", FILE])

The changed files are `git diff --name-only <base>...<head>` of the stage PR; an alert counts when its path is one of them, new or old."""

import argparse
import json
import os
import sys

sys.path[:0] = [
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
]  # -I drops the script dir; the imports below need the tools dir (the driver runs this file by path)
from pipeline import pr_base, pr_findings, pr_findings_brief, pr_mode
from pipeline.configuration import project, repo_path
from pipeline.configuration.gitbranch import work_branch
from pipeline.util import add_common_args

HEADER = "informational input, not a gate"
NO_ALERTS = "- none: no open alert on the changed files"


def _pr_info(repo, br):
    """-> (number, base ref) of the PR of branch BR, None when it has none. Raises pr_base.Blocked or ValueError on a bad reply."""
    r = pr_base._run(["gh", "pr", "view", br, "--json", "number,baseRefName"], repo)
    if r.returncode:
        return None
    info = json.loads(r.stdout or "{}")
    return info["number"], info["baseRefName"]


def _alert_lines(dir_, name, stage) -> list:
    repo = repo_path(dir_)
    br = work_branch(project(dir_), name)
    if not pr_mode.origin_parts(repo)[1]:
        return ["- no GitHub remote: no alert list"]
    info = _pr_info(repo, br)
    if info is None:
        return [f"- no PR for `{br}`: no alert list"]
    number, base = info
    notes: list[str] = []
    found = pr_findings.pr_alerts(repo, number, base, br, say=notes.append, seen=pr_findings_brief.seen_keys(dir_, stage))
    changed = found["diff"]
    if changed is None:
        raise pr_base.Blocked(f"git diff {base}...{br} failed")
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
        lines = _alert_lines(a.dir, a.name, a.stage)
    except (pr_base.Blocked, ValueError, KeyError, TypeError) as e:
        lines = [f"- read error, no alert list: {e}"]
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write("\n".join([f"# {HEADER}", "", f"## Open alerts of the changed files, stage {a.stage}", "", *lines]) + "\n")
    print(f"VERDICT: DONE\nalert list written to {a.out} (informational input, never a gate)")  # a script step reports through this first line
    return 0


if __name__ == "__main__":
    sys.exit(main())
