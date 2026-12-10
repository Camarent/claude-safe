"""The network-need rule (an error): a `Type: code` task whose Done or Test line needs a registry or docs-site lookup (npm view, pip index, curl or wget of an https URL) must be `Type: research` or an ops-N step. A research task is exempt; a URL in plain prose with no fetch is clean."""

import os
import re

from .configuration import NETWORK_NEED_PREFIX, NETWORK_TRIGGER_RE
from .plan_files import task_type
from .task_text import lines
from .util import read_text

TRIGGER_RE = re.compile(NETWORK_TRIGGER_RE, re.I)


def check_network_need(d, tid, repo) -> list[str]:
    """`network-need:` errors of task TID in the stage dir D: its Done or Test line names a registry or docs-site fetch and the task is not `Type: research`. REPO is the repo the task runs in."""
    text = read_text(os.path.join(d, tid + ".md"))
    if task_type(text) != "code":
        return []
    checked = " ".join(value for _, value in lines(text, "Done", "Test"))
    if not TRIGGER_RE.search(checked):
        return []
    return [
        f"{NETWORK_NEED_PREFIX} {tid}: its Done or Test needs a registry or docs-site lookup (network): make it `Type: research`, or move the lookup to an ops-N step"
    ]
