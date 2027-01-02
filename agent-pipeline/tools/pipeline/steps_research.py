"""`Type: research` tasks: the scout (Haiku, read-only) answers, research_apply.py commits the answer, the task's Test lines check it.

Moved out of steps.py; steps.py re-exports the names (`X as X`) for its callers and for the tests that patch them. This module never imports
from pipeline.steps: the dispatch helper `_disp` and the test-run dispatch `_test_run_script` stay in steps.py and are passed in as arguments
(`disp`, `test_run_script`), so a patch on steps still reaches the branch."""

from .briefs import research_prompt, testrun_on
from .configuration import CAUSE_RESEARCH_APPLY, CAUSE_TEST_RUN, DONE, EV_DISPATCH, EV_SKIP, SCOUT, SKIPPED, tool_cmd
from .event_cause import script_ids
from .plan_files import task_type_of
from .plan_testcmd import test_values
from .run import Run
from .steps_history import hint
from .steps_review import review_script
from .util import paths, read_text, work_path


def is_research(a, task) -> bool:
    """True when the task file says `Type: research`: a scout (Haiku, read-only) answers its question; research_apply.py commits the answer to the task's Outputs path; the task's Test lines check it."""
    return task_type_of(getattr(a, "dir", "."), a.stage, task["id"]) == "research"


def _research_ask(a, task, what, rep) -> dict:
    return {"action": "ask_main", "message": f"{task['id']}: {what}; report {rep['file']}" + hint(a, task["id"])}


def never_reported(a, task, last) -> dict:
    return {"action": "ask_main", "message": f"{last['id']} ({last['agent']} on {task['id']}) was dispatched but never reported" + hint(a, task["id"])}


def _research_start(a, task, rid, disp) -> dict:
    d = disp(a, task, rid, SCOUT)
    d["prompt"] = research_prompt(a, task, rid)
    d["why"] = "research task (Type: research): the scout answers it on Haiku, research_apply.py commits the answer, the task's Test lines check it"
    return d


def _research_after_scout(a, task, rid, last) -> dict:
    if last["verdict"] != DONE:
        return _research_ask(a, task, f"scout verdict {last['verdict']} ({last.get('reason', '')})", last)
    return review_script(
        task,
        rid,
        "research apply (the scout's report committed to the task's Outputs path by research_apply.py)",
        f"{tool_cmd('research_apply.py')} --stage {a.stage} --task {task['id']} --dir {getattr(a, 'dir', '.')} --report {last['file']}",
    )


def _research_after_apply(a, task, mine, rid, last, test_run_script):
    if last["verdict"] != DONE:
        return _research_ask(a, task, f"research apply {last['verdict']}: the scout's report was not committed to the task's Outputs path", last)
    text = read_text(work_path(paths(a)[0], f"{task['id']}.md"))
    no_test = is_research(a, task) and not test_values(text)  # only a research task goes without a Test line; for any other the test run says it is missing
    if testrun_on(a) and not no_test and not script_ids(mine, CAUSE_TEST_RUN):
        return test_run_script(a, task, rid, "test run (the task's Test lines check the scout's report on the stage branch checkout)")
    return None


def next_research(a, task, mine, rid, disp, test_run_script):
    """The steps of a `Type: research` task: scout (DONE) -> research_apply.py (commits the report) -> the task's Test lines by script -> done. Anything else goes to the lead once."""
    if any(e["ev"] == EV_SKIP for e in mine):
        return None
    last = mine[-1] if mine else None
    if last is None:
        return _research_start(a, task, rid, disp)
    if last["ev"] == EV_DISPATCH:
        return _research_pending(a, task, last)
    if last.get("role") == SCOUT:
        return _research_after_scout(a, task, rid, last)
    if last.get("role") == "script" and last["id"] in script_ids(mine, CAUSE_RESEARCH_APPLY):
        return _research_after_apply(a, task, mine, rid, last, test_run_script)
    return _research_tail(a, task, last)


def _research_pending(a, task, last):
    """The last event is a dispatch with no report: wait while it runs, else the lead (it was never reported)."""
    if last["id"] in Run.of(a).in_flight:  # still running: its report is not late yet
        return {"action": "wait", "message": f"{last['id']} ({last['agent']} on {task['id']}) still running"}
    return never_reported(a, task, last)


def _research_tail(a, task, last):
    """A step that is no scout, apply or dispatch: DONE or SKIPPED ends the task; anything else goes to the lead."""
    if last["verdict"] in (DONE, SKIPPED):
        return None
    return _research_ask(a, task, "the Test lines failed on the scout's report", last)
