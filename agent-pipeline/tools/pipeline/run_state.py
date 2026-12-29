"""The run-notice state file: one JSON object per run folder, read and merged by the run notice and by the blocked message.
A bad or unwritable file is logged by class only; it never changes the run."""

import json
import logging
import os

from .util import read_text, write_text

logger = logging.getLogger(__name__)


def state_of(state_path: str) -> dict:
    """-> the JSON object of the run-notice state file; {} when it is missing or holds no object (a bad file is logged by class only)."""
    if not os.path.exists(state_path):
        return {}
    try:
        value = json.loads(read_text(state_path))
    except (OSError, ValueError) as err:  # KEEP: a bad state file must not change the run; logged by class only
        logger.error("run notice state unreadable: %s", type(err).__name__)
        return {}
    return value if isinstance(value, dict) else {}


def merge_state(state_path: str, updates: dict) -> None:
    """Write UPDATES into the run-notice state file, keeping its other keys. A failed write is logged by class only: the run goes on."""
    try:
        write_text(state_path, json.dumps({**state_of(state_path), **updates}))
    except OSError as err:  # KEEP: the state file must not change the run; an unwritable file is logged by class only
        logger.error("run notice state write failed: %s", type(err).__name__)
