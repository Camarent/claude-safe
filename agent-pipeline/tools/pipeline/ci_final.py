"""The final test of a phase read from CI (setting `final_gates` = "ci"): push the stage branch, wait for the checks of its PR."""

from . import pr_base, pr_mode, pr_ops
from .configuration import BLOCKED, DONE, FAIL, GH_CHECKS_PENDING_RC, project, repo_path
from .pr_checks import ci_judges, left_to_ci, no_checks
from .pr_ready import draft_checks, red_ci
from .pr_wait import SystemClock
from .run import Run


def _judged(repo, cfg, br, clock) -> tuple[str, str]:
    """-> (verdict, text) of the checks of the open PR of BR; raises BlockedError when they cannot be read or do not end."""
    checks = draft_checks(repo, cfg, br, clock)
    if checks.returncode == GH_CHECKS_PENDING_RC:
        return BLOCKED, f"the head of the PR of {br} moved while its checks were read: retry the step"
    if no_checks(checks):
        return "", f"CI reported no result for {br}"
    if (red := red_ci(repo, cfg, br, checks)) is not None:
        return FAIL, str(red)
    return DONE, "; ".join(x for x in (f"CI green on {br} at {checks.args[-1]}", left_to_ci(repo, cfg)) if x)


def read(a_dir, stage, name, clock=SystemClock) -> tuple[str, str]:
    """-> (verdict, text) of the CI of the stage branch of NAME: DONE green, FAIL red (with the failed logs), BLOCKED when it cannot be read or does not
    end. The verdict is "" when CI proves nothing (no PR, no run, every run skipped), with the reason as text: the caller runs the gates itself."""
    cfg, repo = project(a_dir), repo_path(a_dir)
    if not ci_judges(repo, cfg):
        return "", "CI cannot judge this repo (no `origin`, or work in a nested local repo)"
    verdict, pushed = pr_ops.run("push", a_dir, stage, name)
    if verdict != DONE:
        return verdict, pushed
    br = pr_mode.branch(Run(dir=a_dir, stage=stage), name)
    if pr_base.view(repo, br, "state") != "OPEN":
        return "", f"no open PR of {br} ({pushed})"
    try:
        return _judged(repo, cfg, br, clock)
    except pr_base.BlockedError as err:
        return BLOCKED, str(err)
