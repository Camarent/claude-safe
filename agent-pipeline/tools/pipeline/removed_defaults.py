"""Settings whose default named a script or folder of claude-safe and is empty now. A project that has such a script and does not set the key lost the step
in silence: one line per key says so, until the project sets it (to the old value, or to "" to go without)."""

import json
import os

from .configuration import (
    AFFECTED_SOURCE_ROOT_KEY,
    DEV_GATE_FULL_CMDS_KEY,
    DOCS_LINKS_CMD_KEY,
    ENV_OVERRIDES,
    LOCAL_CONFIG_FILE,
    PIPELINE_JSON,
    PIPELINE_SRC_DIR,
    PREFLIGHT_SOLO_KEY,
    project,
    repo_dir,
)
from .util import read_text

DEV_SCRIPT = "scripts/dev.sh"
TOOLS_DIR = f"{PIPELINE_SRC_DIR}/tools"
REMOVED = (  # (key, the default it had, the path of the project that default needs)
    (DOCS_LINKS_CMD_KEY, f"{DEV_SCRIPT} links", DEV_SCRIPT),
    (DEV_GATE_FULL_CMDS_KEY, [f"{DEV_SCRIPT} cov", f"{DEV_SCRIPT} gate"], DEV_SCRIPT),
    (PREFLIGHT_SOLO_KEY, f"{DEV_SCRIPT} pytest {{ids}}", DEV_SCRIPT),
    (AFFECTED_SOURCE_ROOT_KEY, TOOLS_DIR, TOOLS_DIR),
)


def _keys_set(workspace: str) -> set[str]:
    """-> the keys the project WORKSPACE sets itself, in a file or by the environment. A broken file is reported by project()."""
    texts = [read_text(os.path.join(workspace, name)) for name in (PIPELINE_JSON, LOCAL_CONFIG_FILE)]
    out: set[str] = set()
    for text in (*texts, os.environ.get(ENV_OVERRIDES, "")):
        if text.strip():
            data = json.loads(text)
            out.update(data if isinstance(data, dict) else ())
    return out


def lines(workspace: str) -> list[str]:
    """-> one line per key of REMOVED that the project WORKSPACE does not set although it holds what the old default ran."""
    repo = repo_dir(workspace, project(workspace))
    try:
        own = _keys_set(workspace)
    except ValueError:
        return []
    return [
        f"{PIPELINE_JSON}: `{key}` is not set and has no default any more (it was {json.dumps(old)}), so its step does not run: "
        f"set it to that value, or to {json.dumps(type(old)())} to go without"
        for key, old, needs in REMOVED
        if key not in own and os.path.exists(os.path.join(repo, needs))
    ]
