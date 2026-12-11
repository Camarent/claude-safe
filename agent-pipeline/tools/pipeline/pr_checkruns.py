"""pr-ready check runs of a PR head: read them through the REST API of the commit (never `gh pr checks`), fail closed, and name the red and the pending ones. A read that fails raises CiReadError: it is never read as "no checks"."""

import json

from pipeline import pr_base
from pipeline.configuration import CI_RUNS_LIMIT
from pipeline.configuration.pr_gates import CHECK_CANCELLED_CONCLUSION, CHECK_RED_CONCLUSIONS, CHECK_RUNS_PER_PAGE


class CiReadError(pr_base.Blocked):
    """The check runs of a PR head could not be read: never read as "no checks" (a merge must not pass on it)."""


def _pages(text: str) -> list:
    """-> the JSON documents of a `gh api --paginate` output; CiReadError when one is not JSON or there is none."""
    docs = pr_base.json_pages(text, lambda: CiReadError("gh api gave no JSON for the check runs"))
    if not docs:
        raise CiReadError("gh api gave no JSON for the check runs")
    return docs


def _slug(repo: str, run) -> str:
    """-> owner/name of the repo of REPO, from `gh repo view`; CiReadError when unknown."""
    r = run(["gh", "repo", "view", "--json", "nameWithOwner"], repo)
    if r.returncode:
        raise CiReadError(f"gh repo view failed: {(r.stderr or r.stdout).strip()[-200:]}")
    try:
        slug = json.loads(r.stdout or "{}").get("nameWithOwner")
    except (ValueError, AttributeError):
        slug = None
    if not slug:
        raise CiReadError("gh repo view gave no nameWithOwner: the check runs cannot be read")
    return slug


def check_runs(repo: str, sha: str, run=pr_base._run) -> list[dict]:
    """-> [{name, app, status, conclusion}] (upper case) of every check run of commit SHA, all pages merged. Raises CiReadError when the read fails (no sha, HTTP error, bad JSON)."""
    if not sha:
        raise CiReadError("the head commit of the PR is unknown: check runs cannot be read")
    slug = _slug(repo, run)
    r = run(["gh", "api", f"repos/{slug}/commits/{sha}/check-runs", "--paginate", "-X", "GET", "-f", f"per_page={CHECK_RUNS_PER_PAGE}"], repo)
    if r.returncode:
        raise CiReadError(f"gh api check-runs failed for {sha}: {(r.stderr or r.stdout).strip()[-200:]}")
    rows = []
    for doc in _pages(r.stdout or ""):
        page = doc.get("check_runs") if isinstance(doc, dict) else None
        if not isinstance(page, list):
            raise CiReadError(f"gh api gave no check_runs list for {sha}")
        for x in page:
            if not isinstance(x, dict):
                raise CiReadError(f"gh api gave a bad check run for {sha}")
            app = x.get("app")
            rows.append(
                {
                    "name": x.get("name") or "",
                    "app": (app.get("slug") or "") if isinstance(app, dict) else "",
                    "status": (x.get("status") or "").upper(),
                    "conclusion": (x.get("conclusion") or "").upper(),
                }
            )
    return rows


def _run_list(r, sha: str) -> list:
    """-> the rows of a `gh run list --json` result of commit SHA; CiReadError when the call failed or gave no JSON list."""
    if r.returncode:
        raise CiReadError(f"gh run list failed for {sha}: {(r.stderr or r.stdout).strip()[-200:]}")
    try:
        rows = json.loads(r.stdout or "[]")
    except ValueError:
        raise CiReadError(f"gh run list gave no JSON for {sha}") from None
    if not isinstance(rows, list):
        raise CiReadError(f"gh run list gave no run list for {sha}")
    return rows


def _is_success(x: dict) -> bool:
    """-> True when the workflow run X is COMPLETED with conclusion SUCCESS."""
    return (x.get("status") or "").upper() == "COMPLETED" and (x.get("conclusion") or "").upper() == "SUCCESS"


def settled_by_runs(repo: str, sha: str, run=pr_base._run) -> set[str]:
    """-> the names of the workflow runs of commit SHA whose every run is COMPLETED with conclusion SUCCESS. Raises CiReadError when `gh run list` fails or gives no JSON: a failed read never reads as settled."""
    if not sha:
        raise CiReadError("the head commit of the PR is unknown: workflow runs cannot be read")
    rows = _run_list(run(["gh", "run", "list", "--commit", sha, "--limit", str(CI_RUNS_LIMIT), "--json", "name,status,conclusion"], repo), sha)
    all_success: dict[str, bool] = {}
    for x in rows:
        if isinstance(x, dict):
            name = x.get("name") or ""
            all_success[name] = all_success.get(name, True) and _is_success(x)
    return {name for name, ok in all_success.items() if ok}


def _counted(runs: list[dict]) -> list[dict]:
    """-> the runs that count for a merge: a cancelled run is left out when another run of its name is not cancelled, that run decides (a re-run that passed supersedes the cancelled one)."""
    live = {x["name"] for x in runs if x["conclusion"] != CHECK_CANCELLED_CONCLUSION}
    return [x for x in runs if not (x["conclusion"] == CHECK_CANCELLED_CONCLUSION and x["name"] in live)]


def red(runs: list[dict], optional=()) -> list[str]:
    """-> names of the counted runs (`_counted`) whose conclusion is in CHECK_RED_CONCLUSIONS, or that are COMPLETED with no conclusion (fail closed), except the names in OPTIONAL."""
    return [
        x["name"]
        for x in _counted(runs)
        if (x["conclusion"] in CHECK_RED_CONCLUSIONS or (x["status"] == "COMPLETED" and not x["conclusion"])) and x["name"] not in optional
    ]


def cancelled(runs: list[dict]) -> list[str]:
    """-> names of the counted runs (`_counted`) that are CANCELLED: a run of a head the PR has left is pending, not red (see _pr_checks)."""
    return [x["name"] for x in _counted(runs) if x["conclusion"] == CHECK_CANCELLED_CONCLUSION]


def pending(runs: list[dict], optional=()) -> list[str]:
    """-> names of the runs whose status is not COMPLETED, except the names in OPTIONAL."""
    return [x["name"] for x in runs if x["status"] != "COMPLETED" and x["name"] not in optional]
