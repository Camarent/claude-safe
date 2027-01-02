"""The landing check of a backlog-loop batch: a landing step satisfied in the orch log of its stage, or of the last phase of its feature."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline.backlog_landed import landed
from pipeline.configuration import DONE, EV_REPORT, EV_SKIP, LANDING_STEPS, ORCH_LOG, PHASES_DIR, PLAN_FILE, WORK_DIR
from tests.support.tmpdirs import tracked_mkdtemp

BATCH = "backlog-auto-1"
LAND = LANDING_STEPS[0]
OTHER_LAND = LANDING_STEPS[-1]
DEV_STEP = "task-1"


def _write_log(folder: Path, events: list[dict]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ORCH_LOG).write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    if folder.parent.name == PHASES_DIR:
        with (folder.parent.parent / PLAN_FILE).open("a", encoding="utf-8") as plan:
            plan.write(f"| {folder.name} | g | true |  | src | planned |\n")


def _report(task: str, verdict: str) -> dict:
    return {"ev": EV_REPORT, "task": task, "verdict": verdict}


class LandedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(tracked_mkdtemp())
        self.stage = self.repo / WORK_DIR / BATCH

    def test_missing_logs_are_not_landed(self) -> None:
        self.assertFalse(landed(self.repo, BATCH))

    def test_done_landing_step_in_stage_log_is_landed(self) -> None:
        _write_log(self.stage, [_report(LAND, DONE)])
        self.assertTrue(landed(self.repo, BATCH))

    def test_skipped_landing_step_is_landed(self) -> None:
        _write_log(self.stage, [{"ev": EV_SKIP, "task": OTHER_LAND}])
        self.assertTrue(landed(self.repo, BATCH))

    def test_last_report_of_landing_step_decides(self) -> None:
        _write_log(self.stage, [_report(LAND, DONE), _report(LAND, "FAIL")])
        self.assertFalse(landed(self.repo, BATCH))

    def test_other_step_done_is_not_landed(self) -> None:
        _write_log(self.stage, [_report(DEV_STEP, DONE)])
        self.assertFalse(landed(self.repo, BATCH))

    def test_landing_step_in_last_phase_log_is_landed(self) -> None:
        _write_log(self.stage / PHASES_DIR / "01-build", [_report(DEV_STEP, DONE)])
        _write_log(self.stage / PHASES_DIR / "02-finish", [_report(LAND, DONE)])
        self.assertTrue(landed(self.repo, BATCH))

    def test_a_phase_landed_when_its_feature_did(self) -> None:
        first, last = (self.stage / PHASES_DIR / name for name in ("01-a", "02-finish"))
        _write_log(first, [_report(DEV_STEP, DONE)])
        _write_log(last, [_report(DEV_STEP, DONE)])
        phase = f"{BATCH}/{PHASES_DIR}/01-a"
        self.assertFalse(landed(self.repo, phase))
        _write_log(last, [_report(LAND, DONE)])
        self.assertTrue(landed(self.repo, phase))

    def test_landing_step_in_an_earlier_phase_is_not_landed(self) -> None:
        _write_log(self.stage / PHASES_DIR / "01-build", [_report(LAND, DONE)])
        _write_log(self.stage / PHASES_DIR / "02-finish", [_report(DEV_STEP, DONE)])
        self.assertFalse(landed(self.repo, BATCH))
