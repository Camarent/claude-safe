"""The gh login probe of the backlog loop: refuses a batch before planning when `gh` is not logged in with the batch token."""

from collections.abc import Mapping
from types import SimpleNamespace

from . import pr_mode
from .configuration.backlog_loop import BACKLOG_GH_REFUSAL


def gh_login_refusal(repo: str, env: Mapping[str, str]) -> str:
    """-> BACKLOG_GH_REFUSAL when `origin` is a GitHub remote and `gh auth status` fails with ENV, else ''.

    '' when the repo has no origin or a non-GitHub origin (no gh needed), and '' when the probe could not run (a blip does not stop a batch).
    """
    a = SimpleNamespace(dir=repo)
    if not pr_mode.has_origin(a) or not pr_mode.github_origin(a):
        return ""
    return BACKLOG_GH_REFUSAL if pr_mode.gh_auth(a, env) is False else ""
