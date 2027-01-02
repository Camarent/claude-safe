"""Single home for pipeline constants: verdict words, roles and their allowed verdicts, limits, headless-session flags, and the per-project
settings read from `<workspace>/pipeline.json`. Other modules import from here; do not repeat these literals elsewhere.

A package: each submodule holds one topic. This file resolves every name lazily (module `__getattr__`), so
`from pipeline.configuration import X` keeps working without importing all twenty submodules up front."""

import importlib
import subprocess
from typing import Any

# `project` is also a submodule name: import the function now, so the package attribute is the function, not the module.
from .project import project

__all__ = ["project", "subprocess"]  # project: the re-export that shadows the submodule; subprocess: tests patch configuration.subprocess

# Submodules searched for a name, in order. A name is served by the first submodule that defines it.
_SUBMODULES = (
    "audit",
    "handoff",
    "overload",
    "ci_poll",
    "cite_check",
    "cleanup",
    "defaults",
    "docs_join",
    "early_plan",
    "pipeline_repo",
    "entry_flow",
    "exam_batches",
    "exam_fixes",
    "ask_causes",
    "turn_limits",
    "env",
    "errors",
    "event_causes",
    "flags",
    "gate_runs",
    "gitbranch",
    "home_guard",
    "install_locks",
    "backlog",
    "backlog_chain",
    "backlog_loop",
    "backlog_prune",
    "blocked_notice",
    "layout",
    "limits",
    "net_filter",
    "limits_run",
    "vibe_sign_in",
    "literals",
    "merge_steps",
    "models",
    "outputs",
    "paths",
    "pipeline_src",
    "plan_later",
    "planning",
    "planning_affected",
    "planning_scope",
    "planning_testcmd",
    "planning_wiring",
    "plan_tool",
    "plan_chain",
    "project",
    "project_file",
    "provider_literals",
    "public",
    "publish",
    "qrun",
    "red_brief",
    "release",
    "removed",
    "reviewer_output",
    "retro_lists",
    "review_ready",
    "serve",
    "setting_parsers",
    "status_marks",
    "step_texts",
    "tuning",
    "verdicts",
    "sandbox",
    "vibe_guard",
    "wrappers",
)


def __getattr__(name: str) -> Any:
    """Return the constant or function `name` from the first submodule that has it; cache it in this module."""
    for sub in _SUBMODULES:
        module = importlib.import_module(f".{sub}", __name__)
        if hasattr(module, name):
            value = getattr(module, name)
            globals()[name] = value
            return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """List the module globals plus every public name of every submodule, so tab completion and `dir()` see them."""
    names = set(globals())
    for sub in _SUBMODULES:
        names.update(n for n in dir(importlib.import_module(f".{sub}", __name__)) if not n.startswith("__"))
    return sorted(names)
