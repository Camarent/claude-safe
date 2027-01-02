"""The write rule of a session that may write only its own report (REPORT_ONLY_AGENTS): the input file of `cs-report write` and no other path, but for the
proof scripts of an examiner (exam_scripts).
review_guard.py asks it for a Claude session, vibe_confine.py for a Vibe session."""

import logging
import os

from .configuration import HOST_AGENT_PREFIX, SCRATCH_DIR, SCRATCH_RECORD_SUFFIXES, report_input_path
from .configuration.entry_flow import EXAM_SCRIPTS_DIR
from .configuration.verdicts import EXAMINER, MERGER, REPORT_ONLY_AGENTS
from .feature_entries import entry_of_step
from .open_findings import dispatch_of, looks_of

logger = logging.getLogger(__name__)

EDIT_TOOLS = ("Edit", "file_system.edit")  # the edit tools by their Claude and Vibe names: the merger has one, to resolve a conflict


def plain_name(agent: object) -> str:
    """-> the name of AGENT without the prefix of an old generated copy (HOST_AGENT_PREFIX, for one release); "" when it is no text."""
    return agent.removeprefix(HOST_AGENT_PREFIX) if isinstance(agent, str) else ""


def is_guarded(tool: str, *agents: object) -> bool:
    """-> True when a call of the write tool TOOL is held to the report rule: one of AGENTS (the session's, the hook's) writes only its report."""
    held = {name for agent in agents if (name := plain_name(agent)) in REPORT_ONLY_AGENTS}
    return bool(held) and not (tool in EDIT_TOOLS and held == {MERGER})


def _is_proof_script(path: str, report: str) -> bool:
    """-> True when the real PATH lies in the scripts folder of an entry that the examiner session of REPORT holds, in the stage of that report; no folder on
    the way may be a link."""
    stage_dir = os.path.realpath(os.path.dirname(os.path.dirname(os.path.abspath(report))))
    own = os.path.abspath(report)
    looks = looks_of(own) or [str(dispatch_of(own).get("task"))]  # a session an older version started is the look itself
    entries = filter(None, map(entry_of_step, looks))
    return any(path.startswith(os.path.join(stage_dir, EXAM_SCRIPTS_DIR, entry) + os.sep) for entry in entries)


def _scratch_folder(report: str) -> str:
    """-> the real path of the stage scratch folder beside the reports folder of REPORT, where the briefs tell a session to keep its own scripts."""
    return os.path.join(os.path.realpath(os.path.dirname(os.path.dirname(os.path.abspath(report)))), SCRATCH_DIR)


def _is_scratch_file(path: str, report: str) -> bool:
    """-> True when the real PATH is a file in the stage scratch folder of REPORT and none of the records the pipeline keeps there
    (SCRATCH_RECORD_SUFFIXES). A link in place of the folder, or in it, leads to another real path."""
    return path.startswith(_scratch_folder(report) + os.sep) and not path.endswith(SCRATCH_RECORD_SUFFIXES)


def deny_reason(path: object, cwd: str, report: str, *agents: object) -> str:
    """-> "" when PATH is the input file of the session's own REPORT or a file in its stage scratch folder (_is_scratch_file),
    else why the write is refused. Links and `..` are resolved. A link in place of the
    input file is refused, and so is every path when REPORT is not known. When AGENTS are all the examiner, the proof scripts of the entries of its session
    may be written too."""
    if not report:
        return "This agent may write only its own report, and this session has none (no report path is known). Give the report as your reply."
    source = report_input_path(os.path.abspath(report))
    own = os.path.join(os.path.realpath(os.path.dirname(source)), os.path.basename(source))
    try:
        real = os.path.realpath(os.path.join(cwd, path)) if isinstance(path, str) and path else ""
        examines = {name for agent in agents if (name := plain_name(agent))} == {EXAMINER}
        if real and (real == own or _is_scratch_file(real, report) or (examines and _is_proof_script(real, report))):
            return ""
    except (OSError, ValueError):  # a path the system cannot read is not the report
        logger.debug("cannot resolve %r", path)
    return (
        f"This agent may write only the input of its own report, {source}, and its own scripts in {_scratch_folder(report)}; {path} is another path. "
        "Report a change that is needed, do not make it."
    )
