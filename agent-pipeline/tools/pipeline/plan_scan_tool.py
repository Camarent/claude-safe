"""Scan-tool rule for plan_check: a task whose Goal, Test or Done line runs a scan tool (vulture, knip) the dev sandbox lacks."""

import os
import re

from .configuration import SCAN_FIELD_RE, SCAN_TOOL_LOOK_RE, SCAN_TOOL_MSG, SCAN_TOOL_PREFIX, SCAN_TOOLS
from .util import read_text


def check_scan_tool(d, tid) -> list[str]:
    """`scan-tool:` error: the Goal, Test or Done lines of the task file name a tool from SCAN_TOOLS. One error per task file, for the first tool found. A hit list under a Hit list: line is not searched."""
    text = read_text(os.path.join(d, tid + ".md"))
    fields = "\n".join(m[0] for m in re.finditer(SCAN_FIELD_RE, text))
    for tool in SCAN_TOOLS:
        if re.search(SCAN_TOOL_LOOK_RE.replace("{tool}", re.escape(tool)), fields):
            return [f"{SCAN_TOOL_PREFIX} {tid} runs {tool}, which the dev sandbox lacks: {SCAN_TOOL_MSG}"]
    return []
