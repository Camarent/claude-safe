"""The driver caps the test workers of every step it starts by the number of steps running at once: a wave shares the host CPUs, the driver value replaces one inherited from the lead shell, and a context without a cap runs uncapped."""

import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, driver, gate_workers
from pipeline.configuration import ENV_GATE_KIND, ENV_TEST_WORKERS, GATE_KIND_MUTATION, PYTEST_XDIST_WORKERS_ENV

HOST_CPUS = 8
INHERITED = "99"  # a value the lead shell exports: the driver value must replace it


def _fake_ctx(root: str, log: str) -> SimpleNamespace:
    """A run context with the paths the wave writes to; the dirs are the test's temp dir."""
    return SimpleNamespace(
        stage="s",
        dir=root,
        w=root,
        log=log,
        metrics=os.path.join(root, "metrics.jsonl"),
        tasks=lambda: {},
        wave=1,
        limit=0,
        disp=0,
        sessions=0,
        cost=0.0,
        sess=[],
    )


class RunSlotsCapTest(unittest.TestCase):
    def test_each_start_shares_host_cpus_with_the_steps_running_then(self):
        with tempfile.TemporaryDirectory() as root, mock.patch("os.cpu_count", return_value=HOST_CPUS):
            c = _fake_ctx(root, os.path.join(root, "orch.jsonl"))
            seen = {}
            steps = [{"id": f"d{i}", "agent": "script", "model": "", "prompt": ""} for i in range(3)]
            decisions = iter([{"action": "dispatch", "dispatches": steps}])  # then done: the decision is asked again while steps run

            def fake_safe_run_one(_ctx, d, workers):
                seen[d["id"]] = dict(workers)
                return d, claude.usage({}), {}

            with (
                mock.patch.object(driver, "safe_run_one", side_effect=fake_safe_run_one),
                mock.patch.object(driver.metrics, "session_line"),
            ):
                driver.run_slots(c, ask=lambda: next(decisions, {"action": "done", "message": ""}), admit=lambda _d: None)
        self.assertEqual(seen, {"d0": gate_workers.env(3, HOST_CPUS), "d1": gate_workers.env(2, HOST_CPUS), "d2": gate_workers.env(3, HOST_CPUS)})
        self.assertEqual(seen["d2"][ENV_TEST_WORKERS], "2")


class BatchFirstStartCapTest(unittest.TestCase):
    def test_first_start_of_a_batch_shares_cpus_with_the_whole_batch(self):
        with tempfile.TemporaryDirectory() as root, mock.patch("os.cpu_count", return_value=HOST_CPUS):
            c = _fake_ctx(root, os.path.join(root, "orch.jsonl"))
            starts = []
            steps = [{"id": f"b{i}", "agent": "script", "model": "", "prompt": ""} for i in range(4)]
            decisions = iter([{"action": "dispatch", "dispatches": steps}])
            pool = ThreadPoolExecutor(max_workers=1)  # one worker: the starts run in submit order
            self.addCleanup(pool.shutdown, True)

            def fake_safe_run_one(_ctx, d, workers):
                starts.append((d["id"], workers[ENV_TEST_WORKERS]))
                return d, claude.usage({}), {}

            with (
                mock.patch.object(driver, "safe_run_one", side_effect=fake_safe_run_one),
                mock.patch.object(driver.metrics, "session_line"),
            ):
                driver.run_slots(c, ask=lambda: next(decisions, {"action": "done", "message": ""}), admit=lambda _d: None, pool=pool)
        # first start shares with the batch of 4 (8 CPUs -> "2"); later starts keep the running-count share (running + 1 = 2, 3, 4 steps)
        self.assertEqual(starts, [("b0", "2"), ("b1", "4"), ("b2", "2"), ("b3", "2")])


class RunScriptCapTest(unittest.TestCase):
    def test_script_step_gets_the_driver_cap_over_an_inherited_value(self):
        env_before = {ENV_TEST_WORKERS: INHERITED, PYTEST_XDIST_WORKERS_ENV: INHERITED}
        with tempfile.TemporaryDirectory() as root, mock.patch("os.cpu_count", return_value=HOST_CPUS), mock.patch.dict(os.environ, env_before):
            proc = mock.Mock(args=[], returncode=0)
            proc.communicate.return_value = ("", "")
            real_popen = driver.subprocess.Popen

            def popen_script_only(argv, *args, **kwargs):  # the settings lookup runs git through the same Popen
                return real_popen(argv, *args, **kwargs) if argv[0] == "git" else proc

            with mock.patch.object(driver.subprocess, "Popen", side_effect=popen_script_only) as popen:
                driver.run_script(f"{driver.SCRIPT_PREFIX}x.py", root, timeout=5, env_extra=gate_workers.env(2, HOST_CPUS))
        env = next(c for c in popen.call_args_list if c.args[0][0] != "git").kwargs["env"]
        self.assertEqual(env[ENV_TEST_WORKERS], "4")
        self.assertEqual(env[PYTEST_XDIST_WORKERS_ENV], "4")


class RunOneScriptCapTest(unittest.TestCase):
    def test_script_branch_passes_the_wave_cap_to_run_script(self):
        with tempfile.TemporaryDirectory() as root:
            c = _fake_ctx(root, os.path.join(root, "orch.jsonl"))
            dispatch = {"id": "d3", "agent": "script", "model": "", "prompt": "run.py"}
            with (
                mock.patch.object(driver, "run_script", return_value=claude.usage({})) as run_script,
                mock.patch.object(driver, "wip_commit"),
                mock.patch.object(driver, "orch"),
            ):
                driver.run_one(c, dispatch, gate_workers.env(2, HOST_CPUS))
        env = run_script.call_args.kwargs["env_extra"]
        self.assertEqual(env[ENV_TEST_WORKERS], "4")
        self.assertEqual(env[PYTEST_XDIST_WORKERS_ENV], "4")


class SessionCapTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        self.ctx = _fake_ctx(self.root, os.path.join(self.root, "orch.jsonl"))
        self.workers = gate_workers.env(2, HOST_CPUS)
        self.calls = []

    def _session_of(self, *_args, **kwargs):
        self.calls.append(kwargs)
        return {"result": "", "error": False}

    def test_dev_session_gets_the_cap_in_its_env(self):
        dispatch = {"id": "d1", "agent": "dev", "model": "sonnet", "prompt": "p"}
        with mock.patch.object(driver.session_mod, "session_of", return_value=self._session_of):
            driver._dev_session(self.ctx, dispatch, os.path.join(self.root, "r.md"), [], self.workers)
        self.assertEqual(self.calls[0]["env_extra"][ENV_TEST_WORKERS], "4")

    def test_reviewer_session_gets_the_cap_and_keeps_the_gate_kind(self):
        dispatch = {"id": "d2", "agent": "reviewer", "model": "sonnet", "prompt": "p"}
        with (
            mock.patch.object(driver.session_mod, "session_of", return_value=self._session_of),
            mock.patch.object(driver, "review_begin", return_value=""),
            mock.patch.object(driver, "review_reset", return_value=""),
            mock.patch.object(driver, "dispatch_task", return_value="task-2"),
        ):
            driver._review_session(self.ctx, dispatch, os.path.join(self.root, "r.md"), [], self.workers)
        env = self.calls[0]["env_extra"]
        self.assertEqual(env[ENV_TEST_WORKERS], "4")
        self.assertEqual(env[ENV_GATE_KIND], GATE_KIND_MUTATION)


if __name__ == "__main__":
    unittest.main()
