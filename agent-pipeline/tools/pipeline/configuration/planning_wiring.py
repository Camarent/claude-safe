"""Repo-scope settings of PROJECT_DEFAULTS: the generated-file marker and the `build` commands. Moved out of planning.py to keep it under LINE_LIMIT."""

from .planning import BUILD_SETTING, GENERATED_MARKER_RE

KNIP_CONFIG_FILE = "knip.json"  # the knip config at the repo root

# the repo-scope entries of PROJECT_DEFAULTS; defaults.py merges this dict in
__project_defaults__: dict = {
    "generated_marker": GENERATED_MARKER_RE,  # regex; a tracked file whose first 5 lines match is a generated file: `plan check` warns when one is in Predicted paths, the scope guard allows it when a predicted source changed
    BUILD_SETTING: [],  # the `build` commands (npm ci, a venv, a build): the acceptance step runs them first in its fresh worktree and fails on a failing one; the plan testrun runs them when a Test line's runner is missing
}
