"""The research-task rule: a `Type: research` task writes one tracked output (its `Outputs:` path), and a later task must consume it (depend on the research task and name the path). Code and report tasks are not checked here."""

import os
import re

from .configuration import RESEARCH_PREFIX, RESEARCH_TEST_USE, RESEARCH_WEB_PREFIX, RESEARCH_WEB_RE, WORK_DIR
from .plan_files import paths_in, task_outputs, task_type
from .plan_outputs import check_output_paths
from .plan_testcmd import TEST_LINE_RE
from .task_text import lines
from .util import read_text

WEB_RE = re.compile(RESEARCH_WEB_RE, re.I)


def _consumed(d, tid, out, ents) -> bool:
    """True when a later entry of ENTS depends on TID and its task text names the output path OUT."""
    ids = [x["id"] for x in ents]
    later = ents[ids.index(tid) + 1 :] if tid in ids else []
    return any(tid in x["depends"] and out in read_text(os.path.join(d, x["id"] + ".md")) for x in later)


def check_research(d, e, ents, repo) -> list[str]:
    """`research:` errors of research task E (ENTS: the stage's entries): one `Outputs:` path, which is tracked (plan_outputs rule), no other Predicted path (a research task that writes files is a dev task), no Test: line for a repo Outputs path (a dev task tests what it writes), and a later task that depends on E and names it. A non-research task -> []."""
    tid = e["id"]
    text = read_text(os.path.join(d, tid + ".md"))
    if task_type(text) != "research":
        return []
    problems = []
    goal = " ".join(value for _, value in lines(text, "Goal"))
    if WEB_RE.search(goal):
        problems.append(
            f"{RESEARCH_WEB_PREFIX} {tid}: its Goal needs web access, which scout lacks: split it into an ops-N step where the lead runs the researcher agent (.claude/agents/researcher.md) and relays the reply with the orch.py report --replace command, and make the code tasks depend on that step"
        )
    outs = task_outputs(text)
    if len(outs) != 1:
        return [*problems, f"{RESEARCH_PREFIX} {tid}: a research task names one tracked output in its Outputs: line, found {len(outs)}"]
    out = outs[0]
    if TEST_LINE_RE.search(text) and not (out == WORK_DIR or out.startswith(WORK_DIR + "/")):
        problems.append(f"{RESEARCH_PREFIX} {tid}: a research task with a Test: line writes the repo file {out}: use {RESEARCH_TEST_USE}")
    extra = [p for p in paths_in(text) if p != out]
    if extra:
        problems.append(
            f"{RESEARCH_PREFIX} {tid}: Predicted paths name {', '.join(extra)} besides the Outputs: path; a research task that writes files is a dev task: move those files to a code task"
        )
    problems += check_output_paths(d, tid, repo)
    if not _consumed(d, tid, out, ents):
        problems.append(f"{RESEARCH_PREFIX} {tid}: no later task depends on {tid} and names its output `{out}` in its text")
    return problems
