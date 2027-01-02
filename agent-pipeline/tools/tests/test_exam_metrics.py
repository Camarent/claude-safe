"""The numbers of an examiner session for metrics.jsonl (exam_metrics) and their line in cs-numbers (retro/exam_session_numbers)."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import exam_metrics
from pipeline.exam_blocks import block_path
from retro import exam_session_numbers
from tests.support.entry_stage import FAULT, report
from tests.support.tmpdirs import tracked_mkdtemp

ONE, TWO, THREE = "audit-exam-L7", "audit-exam-L8", "audit-exam-L9"


def answer(n, *calls, context=1000, **extra):
    """-> the transcript record of answer N with the tool CALLS, each (name, input)."""
    content = [{"type": "tool_use", "id": f"t{n}{i}", "name": name, "input": call} for i, (name, call) in enumerate(calls)]
    usage = {"input_tokens": 1, "cache_read_input_tokens": context - 11, "cache_creation_input_tokens": 0, "output_tokens": 10}
    return {"type": "assistant", "message": {"id": f"m{n}", "model": "m", "usage": usage, "content": content}, **extra}


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tracked_mkdtemp())
        self.stage = self.d / ".work" / "s"
        (self.stage / "reports").mkdir(parents=True)
        event = {"ev": "dispatch", "id": "a1", "task": "exam-s1", "role": "examiner", "exam_looks": {look: [] for look in (ONE, TWO, THREE)}}
        (self.stage / "orch.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
        Path(block_path(str(self.stage), "a1", TWO)).write_text(report("partly met", FAULT, word="FIXES"), encoding="utf-8")
        Path(block_path(str(self.stage), "a1", ONE)).write_text(report("met"), encoding="utf-8")

    def fields(self, *records, usd=1.0):
        path = self.d / "t.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        with mock.patch.object(exam_metrics, "transcript_paths", return_value=[str(path)] if records else []):
            return exam_metrics.session_fields(str(self.stage), "a1", {"sid": "x", "cost_usd": usd})

    def wrote(self, entry):
        text = json.dumps({"verdict": "CLEAN", "entry": entry}) + "\n# examiner"
        return ("Write", {"file_path": f"{self.stage}/reports/report-a1.md.in", "content": text})

    def test_each_look_has_its_place_its_answers_and_its_share_of_the_cost(self):
        read = ("Read", {"file_path": "/p/a.py"})
        got = self.fields(
            answer(1, ("Read", {"file_path": f"{self.stage}/audits/exam-pack-L8.md"})),
            answer(2, read),
            answer(2, read),  # a second record of the same answer
            answer(3, self.wrote("L8")),
            answer(9, read, context=500000, isSidechain=True),
            answer(4, read, ("Read", {"file_path": "/p/b.py"})),
            answer(5, self.wrote("L7"), context=90000),
        )
        self.assertEqual((got["end_context"], got["files_read"], got["missed"]), (90000, 2, [THREE]))
        want = [{"look": TWO, "verdict": "FIXES", "answers": 3, "usd": 0.6}, {"look": ONE, "verdict": "CLEAN", "answers": 2, "usd": 0.4}]
        self.assertEqual(got["looks"], want)

    def test_without_a_transcript_the_cost_is_shared_evenly(self):
        got = self.fields()
        self.assertEqual([(row["look"], row["usd"], row["answers"]) for row in got["looks"]], [(ONE, 0.5, 0), (TWO, 0.5, 0)])

    def test_a_session_without_any_report_still_has_its_cost(self):
        for look in (ONE, TWO):
            Path(block_path(str(self.stage), "a1", look)).unlink()
        got = self.fields(usd=0.9)
        self.assertEqual(([row["usd"] for row in got["looks"]], {row["verdict"] for row in got["looks"]}, len(got["missed"])), ([0.3] * 3, {""}, 3))

    def test_another_session_has_none(self):
        (self.stage / "orch.jsonl").write_text('{"ev": "dispatch", "id": "a1", "task": "task-1"}\n', encoding="utf-8")
        self.assertEqual(self.fields(), {})


class NumbersTest(unittest.TestCase):
    def test_the_cost_of_an_entry_holds_its_reruns_and_the_places_their_faults(self):
        def row(*looks, missed=(), context=100000):
            rows = [{"look": look, "verdict": word, "answers": 10, "usd": usd} for look, word, usd in looks]
            return {"exam": {"end_context": context, "files_read": 3, "looks": rows, "missed": list(missed)}}

        sessions = [
            row((ONE, "FIXES", 0.5), (TWO, "CLEAN", 0.3), missed=[THREE]),
            row((THREE, "CLEAN", 0.6), context=60000),
            row((ONE + "-2", "CLEAN", 0.2)),
            {"ev": "session"},
        ]
        got = exam_session_numbers.numbers(sessions)
        self.assertEqual((got["sessions"], got["entries"], got["usd_per_entry"], got["usd_most"], got["missed"]), (3, 3, 0.53, 0.7, 1))
        self.assertEqual(got["fixes_by_place"], {"1": {"looks": 3, "fixes": 1}, "2": {"looks": 1, "fixes": 0}})
        self.assertEqual((got["answers_per_entry_median"], got["answers_per_entry_all_looks"]), (10, 13.3))
        self.assertEqual(exam_session_numbers.numbers(sessions[:1])["answers_per_entry_all_looks"], 10)
        said = exam_session_numbers.line(got)
        for text in (
            "$0.53 per entry with reruns (most $0.70)",
            "end context 100k (most 100k)",
            "answers per entry 10.0 a look, 13.3 with reruns",
            "1 missed",
            "1 of 3 at place 1, 0 of 1 at place 2",
        ):
            self.assertIn(text, said)

    def test_no_such_session_is_no_line(self):
        self.assertEqual(exam_session_numbers.numbers([{"ev": "session"}]), {})


if __name__ == "__main__":
    unittest.main()
