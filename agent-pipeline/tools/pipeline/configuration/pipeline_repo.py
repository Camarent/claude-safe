"""The settings of the one repo that holds the pipeline itself: its launcher, and the check and sync of the installed copy. Any other repo gets none of them."""

import os

from .audit import INSTRUCTION_FILES_KEY
from .layout import LAUNCHER_KEY
from .limits_run import INSTALL_CHECK_KEY, INSTALL_SYNC_KEY
from .pipeline_src import PIPELINE_SRC_DIR

INSTALL_SCRIPT = "scripts/sync-claude-config.sh"  # copies the pipeline of this repo to the host; a repo without it has no installed copy
PIPELINE_REPO_SETTINGS: dict[str, str | list[str]] = {
    LAUNCHER_KEY: "python3 -I scripts/pipeline_auto.py",  # starts a run with the auto permission flags
    INSTALL_CHECK_KEY: f"{INSTALL_SCRIPT} --compare {{work_branch}}",
    INSTALL_SYNC_KEY: f"{INSTALL_SCRIPT} --apply --ref {{work_branch}}",
    # the agents, practices, skills and prompts a host installs, and the two files of the root that sessions follow. It stands here and not in
    # pipeline.json: the pipeline installed on a host reads that file, and one older than the key would refuse it
    INSTRUCTION_FILES_KEY: [f"{PIPELINE_SRC_DIR}/", "CLAUDE.md", "AUDIT.md"],
}


def pipeline_repo_settings(workspace) -> dict[str, str | list[str]]:
    """-> PIPELINE_REPO_SETTINGS when the folder WORKSPACE holds the source of the pipeline, else {}."""
    holds = os.path.isdir(os.path.join(workspace, PIPELINE_SRC_DIR)) and os.path.isfile(os.path.join(workspace, INSTALL_SCRIPT))
    return dict(PIPELINE_REPO_SETTINGS) if holds else {}
