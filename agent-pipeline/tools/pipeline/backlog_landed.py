"""Landing check of a backlog-loop batch: its stage, or the last phase of its feature, has a LANDING_STEPS step satisfied in its orch log."""

from pathlib import Path

from .configuration import DONE, EV_REPORT, EV_SKIP, LANDING_STEPS, ORCH_LOG, PHASES_DIR, PLAN_FILE, WORK_DIR
from .plan_phases import parse_phase_rows
from .steps_history import history
from .util import read_jsonl, read_text


def landed(repo: Path, batch: str) -> bool:
    """True when a LANDING_STEPS step is satisfied in the orch log of the batch's stage, or of the last phase of its feature. Plan.md says which phase that
    is: an archived folder, or one an earlier plan left, is none of the feature's. BATCH may be a phase: it landed with its feature, unless its own log began
    after that, as the log of a phase that is planned again does."""
    own = read_jsonl(repo / WORK_DIR / batch / ORCH_LOG)
    if _landing(own):
        return True
    name, _, phase = batch.partition(f"/{PHASES_DIR}/")
    feature = repo / WORK_DIR / name
    rows = parse_phase_rows(read_text(feature / PLAN_FILE))
    if not rows:
        return False
    found = _landing(read_jsonl(feature / PHASES_DIR / rows[-1]["dir"] / ORCH_LOG))
    if not found or not phase:
        return bool(found)
    return bool(own) and own[0].get("t", 0) <= found.get("t", 0)


def _landing(evs: list[dict]) -> dict:
    """-> the event in EVS that satisfied a LANDING_STEPS step: a skip, or a last report that is DONE (the rule the phase run uses); {} when none did."""
    for step in LANDING_STEPS:
        mine = history(evs, step)
        reps = [e for e in mine if e["ev"] == EV_REPORT]
        if skips := [e for e in mine if e["ev"] == EV_SKIP]:
            return skips[-1]
        if reps and reps[-1]["verdict"] == DONE:
            return reps[-1]
    return {}
