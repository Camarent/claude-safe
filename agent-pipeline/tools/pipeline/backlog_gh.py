"""The gh login probe of the backlog loop: refuses a batch before planning when `gh` is not logged in with the batch token."""

from collections.abc import Mapping
from types import SimpleNamespace

from . import pr_mode
from .configuration.backlog_loop import BACKLOG_GH_REFUSAL


def gh_login_refusal(repo: str, env: Mapping[str, str]) -> str:
    """-> BACKLOG_GH_REFUSAL when `origin` is a GitHub remote and `gh auth status` fails with ENV, else ''.

    '' when the PR flow does not need gh (`pr_mode.gh_needed`: no origin, non-GitHub origin, `"pr": false`), and '' when the probe could not run (a blip does not stop a batch).
    """
    a = SimpleNamespace(dir=repo)
    if not pr_mode.gh_needed(a):
        return ""
    return BACKLOG_GH_REFUSAL if pr_mode.gh_auth(a, env) is False else ""
