"""The write rule of a session that may write only its own report (REPORT_ONLY_AGENTS): the input file of `cs-report write` and no other path, but for the
proof scripts of an examiner (exam_scripts).
review_guard.py asks it for a Claude session, vibe_confine.py for a Vibe session."""

import logging
import os
import re

from .configuration import HOST_AGENT_PREFIX, report_input_path
from .configuration.entry_flow import ENTRY_ID_PATTERN, EXAM_SCRIPTS_DIR, EXAMINER_STEP_PREFIX
from .configuration.verdicts import EXAMINER, MERGER, REPORT_ONLY_AGENTS

logger = logging.getLogger(__name__)

EDIT_TOOLS = ("Edit", "file_system.edit")  # the edit tools by their Claude and Vibe names: the merger has one, to resolve a conflict


def plain_name(agent: object) -> str:
    """-> the name of AGENT without the prefix of an old generated copy (HOST_AGENT_PREFIX, for one release); "" when it is no text."""
    return agent.removeprefix(HOST_AGENT_PREFIX) if isinstance(agent, str) else ""


def is_guarded(tool: str, *agents: object) -> bool:
    """-> True when a call of the write tool TOOL is held to the report rule: one of AGENTS (the session's, the hook's) writes only its report."""
    held = {name for agent in agents if (name := plain_name(agent)) in REPORT_ONLY_AGENTS}
    return bool(held) and not (tool in EDIT_TOOLS and held == {MERGER})


def _is_proof_script(path: str, report: str, step: str) -> bool:
    """-> True when the real PATH lies in the scripts folder of the entry that examiner STEP judges, in the stage that holds REPORT; no folder on the way may
    be a link."""
    entry = re.match(re.escape(EXAMINER_STEP_PREFIX) + f"({ENTRY_ID_PATTERN})", step)
    stage_dir = os.path.realpath(os.path.dirname(os.path.dirname(os.path.abspath(report))))
    return entry is not None and path.startswith(os.path.join(stage_dir, EXAM_SCRIPTS_DIR, entry[1]) + os.sep)


def deny_reason(path: object, cwd: str, report: str, *agents: object, step: str = "") -> str:
    """-> "" when PATH is the input file of the session's own REPORT, else why the write is refused. Links and `..` are resolved. A link in place of the
    input file is refused, and so is every path when REPORT is not known. When AGENTS are all the examiner, the proof scripts of the entry of its STEP may be
    written too."""
    if not report:
        return "This agent may write only its own report, and this session has none (no report path is known). Give the report as your reply."
    source = report_input_path(os.path.abspath(report))
    own = os.path.join(os.path.realpath(os.path.dirname(source)), os.path.basename(source))
    try:
        real = os.path.realpath(os.path.join(cwd, path)) if isinstance(path, str) and path else ""
        examines = {name for agent in agents if (name := plain_name(agent))} == {EXAMINER}
        if real and (real == own or (examines and _is_proof_script(real, report, step))):
            return ""
    except (OSError, ValueError):  # a path the system cannot read is not the report
        logger.debug("cannot resolve %r", path)
    return f"This agent may write only the input of its own report, {source}; {path} is another path. Report a change that is needed, do not make it."
