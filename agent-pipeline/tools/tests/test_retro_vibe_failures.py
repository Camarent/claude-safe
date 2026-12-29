"""retro/retro_vibe_failures.py: the Vibe failures section of the feature retro and the stage retro numbers.

Source: the provider_fallback events of orch.jsonl with provider vibe (fields dispatch, role, kind, error, seconds).
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import EV_PROVIDER_FALLBACK, ORCH_LOG, READ_ONLY_FLAG
from retro import feature_retro, retro_numbers, retro_vibe_failures


def fallback(provider="vibe", dispatch="d1", role="dev", kind="blocked", error="x", seconds=10.0):
    return {"ev": EV_PROVIDER_FALLBACK, "provider": provider, "dispatch": dispatch, "role": role, "kind": kind, "error": error, "seconds": seconds}


class VibeFailureSectionTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name

    def orch(self, name, *events):
        path = os.path.join(self.dir, name, ORCH_LOG)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            for e in events:
                fh.write(json.dumps(e) + "\n")
        return path

    def text(self, paths):
        return "\n".join(retro_vibe_failures.section(paths))

    def test_one_line_per_failure_with_dispatch_cause_and_time(self):
        path = self.orch("a", fallback(kind="turn_cap", error="vibe turn cap: 40 steps", seconds=12.5))
        text = self.text([path])
        self.assertIn("- vibe failure d1, role dev: cause turn_cap: vibe turn cap: 40 steps, time lost 12.5s", text)

    def test_kind_not_named_by_provider_vibe_shows_as_unknown_with_error(self):
        path = self.orch("a", fallback(kind="weird_kind", error="boom happened"), fallback(kind="", error="empty kind", dispatch="d2"))
        text = self.text([path])
        self.assertIn("cause unknown: boom happened", text)
        self.assertIn("- vibe failure d2, role dev: cause unknown: empty kind", text)
        self.assertNotIn("weird_kind", text)

    def test_known_crash_kind_keeps_its_name(self):
        path = self.orch("a", fallback(kind="crash", error="segfault"))
        self.assertIn("cause crash: segfault", self.text([path]))

    def test_total_time_lost_is_summed(self):
        path = self.orch("a", fallback(seconds=10.0), fallback(dispatch="d2", seconds=2.5))
        self.assertIn("- vibe failures: 2, time lost 12.5s", self.text([path]))

    def test_no_failure_says_none(self):
        path = self.orch("a", fallback(provider="mistral"))
        self.assertIn("- vibe failures: none", self.text([path]))
        self.assertIn("- vibe failures: none", self.text([]))

    def test_reads_every_given_log(self):
        a = self.orch("p1", fallback(dispatch="d1"))
        b = self.orch("p2", fallback(dispatch="d9"))
        text = self.text([a, b])
        self.assertIn("vibe failure d1,", text)
        self.assertIn("vibe failure d9,", text)
        self.assertIn("- vibe failures: 2, time lost 20.0s", text)


class FeatureRetroMainTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name
        for ph, dispatch in (("01-a", "d1"), ("02-b", "d2")):
            path = os.path.join(self.dir, "phases", ph, ORCH_LOG)
            os.makedirs(os.path.dirname(path))
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(fallback(dispatch=dispatch, seconds=3.0)) + "\n")

    def test_feature_retro_lists_failures_of_all_phases(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            feature_retro.main(["--feature-dir", self.dir])
        text = out.getvalue()
        self.assertIn("## Vibe failures (script)", text)
        self.assertIn("- vibe failure d1, role dev", text)
        self.assertIn("- vibe failure d2, role dev", text)
        self.assertIn("- vibe failures: 2, time lost 6.0s", text)
        self.assertFalse([x for x in text.splitlines() if feature_retro.SIGNAL_RE.match(x)])


class StageRetroNumbersMainTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name
        self.projects = os.path.join(self.dir, "projects")
        os.makedirs(self.projects)
        self.orch = os.path.join(self.dir, "stage", ORCH_LOG)
        os.makedirs(os.path.dirname(self.orch))
        with open(self.orch, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(fallback(dispatch="d7", seconds=4.0)) + "\n")

    def test_stage_retro_numbers_list_the_stage_failures(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            retro_numbers.main([self.projects, "--orch", self.orch, READ_ONLY_FLAG])
        text = out.getvalue()
        self.assertIn("## Vibe failures (script)", text)
        self.assertIn("- vibe failure d7, role dev", text)
        self.assertIn("- vibe failures: 1, time lost 4.0s", text)
        self.assertFalse([x for x in text.splitlines() if feature_retro.SIGNAL_RE.match(x)])


if __name__ == "__main__":
    unittest.main()
