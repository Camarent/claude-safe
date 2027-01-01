"""pr-ready check runs of a PR head: read them through the REST API of the commit (never `gh pr checks`), fail closed, and name the red and the pending ones. A read that fails raises CiReadError: it is never read as "no checks"."""

import json

from pipeline import pr_base
from pipeline.configuration.pr_gates import (
    ACTIONS_APP_SLUG,
    ACTIONS_RUN_URL_RE,
    CHECK_CANCELLED_CONCLUSION,
    CHECK_RED_CONCLUSIONS,
    CHECK_RUNS_FORBIDDEN_MARKERS,
    CHECK_RUNS_PER_PAGE,
    CHECK_SKIPPED_CONCLUSION,
)


class CiReadError(pr_base.BlockedError):
    """The check runs of a PR head could not be read: never read as "no checks" (a merge must not pass on it)."""


class CheckRunsForbiddenError(CiReadError):
    """The check runs of a PR head answer 403 (the token may not read them): the workflow runs of the head are the only read left."""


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


def _row(x, sha: str) -> dict:
    """-> the {name, app, status, conclusion} row (upper case) of one check run X of commit SHA, plus `run_id`, its workflow run,
    when its details_url names one; CiReadError when X is not a dict."""
    if not isinstance(x, dict):
        raise CiReadError(f"gh api gave a bad check run for {sha}")
    app = x.get("app")
    own = ACTIONS_RUN_URL_RE.search(x.get("details_url") or "")
    return {
        **({"run_id": int(own.group(1))} if own else {}),
        **({"job_id": x["id"]} if own and isinstance(x.get("id"), int) else {}),  # of an Actions check run: its id is the id of the job
        "name": x.get("name") or "",
        "app": (app.get("slug") or "") if isinstance(app, dict) else "",
        "status": (x.get("status") or "").upper(),
        "conclusion": (x.get("conclusion") or "").upper(),
    }


def check_runs(repo: str, sha: str, run=pr_base.run) -> list[dict]:
    """-> [{name, app, status, conclusion}] (upper case) of every check run of commit SHA, all pages merged. Raises CiReadError when the read fails (no sha, HTTP error, bad JSON)."""
    if not sha:
        raise CiReadError("the head commit of the PR is unknown: check runs cannot be read")
    slug = _slug(repo, run)
    r = run(["gh", "api", f"repos/{slug}/commits/{sha}/check-runs", "--paginate", "-X", "GET", "-f", f"per_page={CHECK_RUNS_PER_PAGE}"], repo)
    if r.returncode:
        if all(m in f"{r.stderr or ''} {r.stdout or ''}".lower() for m in CHECK_RUNS_FORBIDDEN_MARKERS):
            raise CheckRunsForbiddenError(f"gh api check-runs forbidden (403) for {sha}")
        raise CiReadError(f"gh api check-runs failed for {sha}: {(r.stderr or r.stdout).strip()[-200:]}")
    rows: list[dict] = []
    for doc in _pages(r.stdout or ""):
        page = doc.get("check_runs") if isinstance(doc, dict) else None
        if not isinstance(page, list):
            raise CiReadError(f"gh api gave no check_runs list for {sha}")
        rows.extend(_row(x, sha) for x in page)
    return rows


def is_success(x: dict) -> bool:
    """-> True when the workflow run X is COMPLETED with conclusion SUCCESS."""
    return (x.get("status") or "").upper() == "COMPLETED" and (x.get("conclusion") or "").upper() == "SUCCESS"


def settled_actions(checks: list[dict], workflow_rows: list[dict]) -> list[dict]:
    """-> the pending check runs (of CHECKS, `check_runs` rows) of the Actions app that the workflow runs of the same commit (WORKFLOW_ROWS, `_ci_runs` rows) settle: they are settled when there is at least one workflow run and every one is COMPLETED with SUCCESS. A check run of another app, or any check run while a workflow run is not green, is never settled."""
    if not workflow_rows or not all(is_success(x) for x in workflow_rows):
        return []
    return [x for x in checks if x["app"] == ACTIONS_APP_SLUG and x["status"] != "COMPLETED"]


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


def _passed(runs: list[dict], name: str) -> bool:
    """-> True when a run named NAME succeeded."""
    return any(x["name"] == name and is_success(x) for x in runs)


def not_passed(runs: list[dict], required=()) -> list[str]:
    """-> the red names, then the names in REQUIRED with no successful run (missing, skipped, neutral)."""
    bad = red(runs)
    return bad + [f"{n} (required, no success)" for n in required if n not in bad and not _passed(runs, n)]


def awaited(runs: list[dict], required=()) -> list[str]:
    """-> the names in REQUIRED with no run yet: a workflow may register late. [] when a run is red: the answer is known, nothing is waited for."""
    names = {x["name"] for x in runs}
    return [] if red(runs) else [n for n in required if n not in names]


def settled_required(x: dict, workflow_rows: list[dict]) -> dict:
    """-> the row X of a pending required check run: as a success when its own workflow run (`run_id`) is in WORKFLOW_ROWS and succeeded, else
    unchanged, so still pending: the green runs of other workflows prove nothing about it."""
    own = [r for r in workflow_rows if r.get("id") is not None and r["id"] == x.get("run_id")]
    return {**x, "status": "COMPLETED", "conclusion": "SUCCESS"} if own and all(is_success(r) for r in own) else x


def cancelled(runs: list[dict]) -> list[str]:
    """-> names of the counted runs (`_counted`) that are CANCELLED: a run of a head the PR has left is pending, not red (see _pr_checks)."""
    return [x["name"] for x in _counted(runs) if x["conclusion"] == CHECK_CANCELLED_CONCLUSION]


def only_cancelled(runs: list[dict]) -> list[str]:
    """-> the cancelled names when nothing else is red: someone stopped the runs, the code is not judged. [] when a run failed, as a failure
    may cancel its siblings."""
    return [] if failed(runs) else cancelled(runs)


def failed(runs: list[dict]) -> list[str]:
    """-> names of the red runs that were not cancelled: one of them decides the head, whatever its other runs still say."""
    return red([x for x in runs if x["conclusion"] != CHECK_CANCELLED_CONCLUSION])


def skipped(runs: list[dict]) -> list[str]:
    """-> names of the runs that are SKIPPED."""
    return [x["name"] for x in runs if x["conclusion"] == CHECK_SKIPPED_CONCLUSION]


def pending(runs: list[dict], optional=()) -> list[str]:
    """-> names of the runs whose status is not COMPLETED, except the names in OPTIONAL."""
    return [x["name"] for x in runs if x["status"] != "COMPLETED" and x["name"] not in optional]
