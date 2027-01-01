"""--dry-run of the wave driver: walks a stage in a scratch copy, answering every dispatch with a stub verdict. Nothing real runs. cli_wave re-exports these names."""

import contextlib
import json
import os
import shutil
import tempfile

from . import driver, entry, limits, webskip
from .briefs import ENV_DRY_NO_CCN
from .configuration import (
    CLEAN,
    DONE,
    EV_DISPATCH,
    EXIT_LIMIT,
    LOCAL_CONFIG_FILE,
    PASS,
    PROJECT_FILE,
    SKIPPED,
    TOOLS_DIR,
    WAVE_STEP_CAP,
    WAVE_UNLIMITED,
    WORK_DIR,
    tool_cmd,
)
from .configuration import CLEANUP_STEP as CLEANUP_STEP
from .configuration.entry_flow import EXAM_MET, UNCHECKED_KEY
from .configuration.exam_batches import EXAM_LOOKS_KEY, SCENARIO_COVERS, SCENARIO_DOES, SCENARIO_RAN, SCENARIOS_KEY
from .configuration.status_marks import MARK_EXAMINATION, MARK_VERDICT, STATUS_FENCE
from .configuration.verdicts import EXAMINER
from .ctx import Ctx
from .exam_blocks import block_path
from .exam_proof import ground_of
from .run import Run
from .util import read_jsonl, work_path, write_text

STUB_VERDICT = {"reviewer": PASS, "tester": PASS, "web-tester": PASS, "sec-auditor": CLEAN, "arch-auditor": CLEAN, "ux-reviewer": CLEAN, EXAMINER: CLEAN}


def _dry_copy(a):
    """-> (scratch dir, Ctx on it), or None when the stage dir does not exist."""
    top = a.stage.split("/")[0]  # a phase `F/phases/NN-x`: copy the whole feature folder (Plan.md and the sibling phases decide who is audited)
    src = os.path.join(a.dir, WORK_DIR, top)
    if not os.path.isdir(os.path.join(a.dir, WORK_DIR, a.stage)):
        print(f"no such stage dir: {os.path.join(a.dir, '.work', a.stage)}")
        return None
    tmp = tempfile.mkdtemp(prefix="wave-dry-")  # the caller removes it
    shutil.copytree(src, os.path.join(tmp, WORK_DIR, top), ignore=shutil.ignore_patterns("wave.lock"))
    for f in os.listdir(a.dir):
        if (f.endswith(".md") or f in (PROJECT_FILE, LOCAL_CONFIG_FILE)) and os.path.isfile(os.path.join(a.dir, f)):
            shutil.copy(os.path.join(a.dir, f), tmp)
    return tmp, Ctx(Run.of(a).at(dir=tmp))


def _stub_plan(a):
    """--stub TASK:ROLE=V1[,V2...] (repeatable) -> {(task, role): [verdicts]}, built once per walk."""
    return Run.of(a).stub_plan


def _stub_examination(w: str, look: str) -> str:
    """-> what the clean stub report on LOOK needs besides its verdict line: an examination the driver takes as proof."""
    ground = ground_of(w, look)
    ran = {SCENARIO_DOES: "stub", SCENARIO_RAN: "stub", SCENARIO_COVERS: sorted(ground.files | ground.functions)[:1] or ["stub"]}
    exam = {"status": EXAM_MET, "findings": [], UNCHECKED_KEY: [], SCENARIOS_KEY: [ran]}
    return f"```{STATUS_FENCE}\n{json.dumps({MARK_VERDICT: CLEAN, MARK_EXAMINATION: exam})}\n```\n"


def _dry_look_reports(c, d, looks) -> None:
    """Write the clean report a session D of several LOOKS keeps for each of them."""
    for look in looks:
        write_text(block_path(c.w, d["id"], look), f"VERDICT: {CLEAN}\n{_stub_examination(c.w, look)}")


def _records_skip(d) -> bool:
    """-> True when D is the script step that records a check which cannot run here."""
    return d["agent"] == "script" and any(f"{tool_cmd('ops_steps.py')} {c} " in d["prompt"] for c in webskip.SKIP_CMDS)


def _dry_answer(a, c, tmp, d, steps):
    """Print one dispatch and answer it with its stub verdict."""
    print(
        f"step {steps} {d['id']} {d['agent']}/{d['model'] or '-'}"
        + (f"/{d['effort']}" if d.get("effort") else "")
        + (f"  {d['prompt'].replace(TOOLS_DIR, '<tools>')[:110]}" if d["agent"] == "script" else "")
    )
    event = next(e for e in read_jsonl(c.log) if e["ev"] == EV_DISPATCH and e["id"] == d["id"])  # `orch next` strips the task from the dispatch
    task, looks = event["task"], event.get(EXAM_LOOKS_KEY)
    agent = EXAMINER if event["role"] == EXAMINER else d["agent"]  # the step of a look is a script that stands in for the examiner
    verdict = DONE if looks else STUB_VERDICT.get(agent, DONE)
    _dry_look_reports(c, d, looks or ())
    if _records_skip(d):
        verdict = SKIPPED  # the step records a check that cannot run: its only good answer
    forced = _stub_plan(a).get((task, agent))
    if forced:  # --stub: this task's role answers the listed verdicts in order, the last one repeats
        verdict = forced.pop(0) if len(forced) > 1 else forced[0]
    body = _stub_examination(c.w, task) if agent == EXAMINER else ""
    write_text(work_path(c.w, f"report-{d['id']}.md", create=True), f"VERDICT: {verdict}\n{body}")
    driver.orch_inproc("report", a.stage, tmp, "--id", d["id"])


@contextlib.contextmanager
def _dry_env():
    """Set ENV_DRY_NO_CCN for the walk; the orch subprocesses inherit it. Restored after."""
    old = os.environ.get(ENV_DRY_NO_CCN)
    os.environ[ENV_DRY_NO_CCN] = "1"
    try:
        yield
    finally:
        if old is None:
            os.environ.pop(ENV_DRY_NO_CCN, None)
        else:
            os.environ[ENV_DRY_NO_CCN] = old


def dry_walk(a) -> int:
    """--dry-run: walk the whole stage in a scratch copy of .work/S (and the top-level *.md and pipeline.json), answering every dispatch with a stub verdict. Prints one line per dispatch. Nothing real runs, the real state is untouched."""
    a = Run.of(a)
    copied = _dry_copy(a)
    if copied is None:
        return 1
    tmp, c = copied
    try:
        with _dry_env():
            return _dry_loop(a, tmp, c)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _dry_loop(a, tmp, c):
    n = steps = 0  # n: Sonnet and Opus sessions only (as in the real run); steps bounds the loop whatever the plan does
    while n < (a.max_dispatches or WAVE_UNLIMITED) and steps < WAVE_STEP_CAP:
        r = driver.orch_inproc("next", a.stage, tmp)
        act = r.get("action")
        if act != "dispatch":
            print(f"{act}: {r.get('message', '')[:200]}")
            return 0
        steps += 1
        for d in r["dispatches"]:
            n += d["agent"] != "script" and limits.is_heavy(d["agent"], d.get("model"))
            _dry_answer(a, c, tmp, d, steps)
    print(entry.limit_line(f"{n} Sonnet/Opus dispatches, {steps} steps"))
    return EXIT_LIMIT
