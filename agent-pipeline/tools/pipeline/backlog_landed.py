"""Landing check of a backlog-loop batch: its stage, or the last phase of its feature, has a LANDING_STEPS step satisfied in its orch log."""

from pathlib import Path

from .configuration import DONE, EV_REPORT, EV_SKIP, LANDING_STEPS, ORCH_LOG, PHASES_DIR, WORK_DIR
from .steps_history import history
from .util import read_jsonl


def landed(repo: Path, batch: str) -> bool:
    """True when a LANDING_STEPS step is satisfied in the orch log of the batch's stage, or of the last phase of a feature with phases. BATCH may be a phase:
    it landed when its feature did."""
    logs = [repo / WORK_DIR / batch / ORCH_LOG]
    phases = repo / WORK_DIR / batch.partition(f"/{PHASES_DIR}/")[0] / PHASES_DIR
    names = sorted(p.name for p in phases.iterdir() if p.is_dir()) if phases.is_dir() else []
    if names:
        logs.append(phases / names[-1] / ORCH_LOG)
    return any(_satisfied(read_jsonl(log), step) for log in logs for step in LANDING_STEPS)


def _satisfied(evs: list[dict], step: str) -> bool:
    """True when the step was skipped, or its last report is DONE (the rule the phase run uses)."""
    mine = history(evs, step)
    reps = [e for e in mine if e["ev"] == EV_REPORT]
    return any(e["ev"] == EV_SKIP for e in mine) or bool(reps and reps[-1]["verdict"] == DONE)
