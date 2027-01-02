"""provider_vibe: claude.usage result shape, argv and config dir, retries on transient failures, time limit, crash, concurrency cap, diff check, API key."""

import json
import os
import sys
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, vibe_guard, vibe_journal
from pipeline import provider_vibe as pv
from pipeline.configuration import (
    ENV_OUTPUT_FILES,
    ENV_REPORT_FILE,
    ENV_SCRATCH_DIR,
    MISTRAL_LARGE,
    PRACTICES_DIR,
    TOOLS_DIR,
    VIBE_BACKOFF_S,
    VIBE_MAX_PARALLEL,
    VIBE_RETRIES,
    VIBE_TIME_CAP_S,
    VIBE_TURN_CAP_MARK,
)
from tests.support.tmpdirs import tracked_mkdtemp
from tests.support.vibe_home import without_sign_in

KEY = "sk-test-FAKEKEY-123"
ROUTE = {"model": MISTRAL_LARGE, "reasoning": "medium", "max_turns": 40, "time_limit": 900}
AGENT_TOOLS = ("Read", "Edit", "Bash", "Task")
FAKE_REPLIES = {"stub": "REPORT a182", "noverdict": "done, nothing to report", "report": "REPORT a133", "notes": "REPORT a133", "noreport": "REPORT a133"}
# the report file each mode writes at the report env path; `noreport` writes none
FAKE_REPORTS = {"report": "VERDICT: DONE\n", "stub": "REPORT a182\n", "notes": "notes, no verdict line\n"}

# fake vibe: the mode is the prompt text `mode=<name>`; every call appends its argv to LOG; `concurrent` marks +/- in CONC around a hold
# the final answer per mode; the other modes answer a report with its VERDICT line (the decoy)
FAKE_VIBE = """
import json, os, sys, time
replies = {reply!r}
args = sys.argv[1:]
outdir = args[args.index("--output-dir") + 1]
with open(args[args.index("--prompt-file") + 1], encoding="utf-8") as f:
    mode = f.read().split("=", 1)[1]
with open({log!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": args, "vibe_home": os.environ.get("VIBE_HOME"), "files": sorted(os.listdir(os.environ.get("VIBE_HOME") or ".")), "mode": mode, "env": dict(os.environ)}}) + "\\n")
if mode == "rate":
    sys.stderr.write("HTTP 429 rate limit exceeded\\n")
    sys.exit(1)
if mode == "server":
    sys.stderr.write("HTTP 503 unavailable\\n")
    sys.exit(1)
if mode == "network":
    sys.stderr.write("connection reset by peer\\n")
    sys.exit(1)
if mode == "crash":
    sys.stderr.write("boom\\n")
    sys.exit(2)
if mode == "hang":
    time.sleep(10)  # exists only to be killed by the time cap: nothing waits for it to end
if mode == "concurrent":
    with open({conc!r}, "a", encoding="utf-8") as f:
        f.write("+\\n")
    time.sleep(0.3)
    with open({conc!r}, "a", encoding="utf-8") as f:
        f.write("-\\n")
calls = [{{"tool": "bash", "command": "lp nav def run"}}] * 3 + [{{"tool": "read", "command": "x.py"}}]
if mode == "lp":
    calls = [{{"tool": "bash", "command": "lp find usage"}}, {{"tool": "bash", "command": "lp nav refs usage"}}, {{"tool": "bash", "command": "lp nav def usage"}}]
if mode == "denied":
    calls = [{{"tool": "bash", "command": "rm x", "status": "denied"}}]
export = {{
    "usage": {{"input_tokens": 1000, "cached_tokens": 200, "output_tokens": 100}},
    "steps": 4,
    "result": "" if mode == "noresult" else ("vibe blocked: 3 tool calls needed an approval" if mode == "blocked" else replies.get(mode, "VERDICT: DONE\\ndone")),
    "tool_calls": calls,
}}
with open(os.path.join(outdir, "export.json"), "w", encoding="utf-8") as f:
    json.dump(export, f)
report = {reports!r}.get(mode)
target = os.environ.get({report_env!r})
if report is not None and target:
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        f.write(report)
if mode == "timelimit":
    sys.exit(3)
"""


class VibeTests(unittest.TestCase):
    def setUp(self):
        without_sign_in(self)
        self.tmp = tracked_mkdtemp(prefix="pv-test-")
        self.log = os.path.join(self.tmp, "calls.jsonl")
        self.conc = os.path.join(self.tmp, "conc.txt")
        self.scratch = os.path.join(self.tmp, "scratch")
        self.cwd = os.path.join(self.tmp, "worktree")
        os.makedirs(self.cwd)
        fake = os.path.join(self.tmp, "fake_vibe.py")
        Path(fake).write_text(
            FAKE_VIBE.format(log=self.log, conc=self.conc, reply=FAKE_REPLIES, reports=FAKE_REPORTS, report_env=ENV_REPORT_FILE), encoding="utf-8"
        )
        self.vibe = (sys.executable, "-I", fake)
        self.sleeps = []
        env = mock.patch.dict(os.environ, {ENV_SCRATCH_DIR: self.scratch}, clear=False)
        env.start()
        self.addCleanup(env.stop)

    def run_mode(self, mode, env_extra=None, **kw):
        return pv.run(ROUTE, f"mode={mode}", self.cwd, 30, env_extra or {}, AGENT_TOOLS, shape=claude.usage, vibe_cmd=self.vibe, sleep=self.sleeps.append, **kw)

    def calls(self):
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def test_session_without_a_scratch_dir_gets_a_private_one_that_is_removed(self):
        # the plan, plan-review and fix-plan sessions are routed but carry no stage scratch dir: a live run failed with "PIPELINE_SCRATCH_DIR is not set"
        os.environ.pop(ENV_SCRATCH_DIR)
        seen = []
        real = vibe_guard.confine

        def spy(worktree, home, scratch=None, *rest):
            seen.append(scratch)
            return real(worktree, home, scratch, *rest)

        with mock.patch.object(vibe_guard, "confine", side_effect=spy):
            res = self.run_mode("ok")
        self.assertFalse(res["clean_failure"], res)
        self.assertTrue(seen[0])
        self.assertFalse(os.path.exists(seen[0]), "the private scratch dir must be removed when the run ends")

    def test_the_report_file_of_the_session_reaches_confine(self):
        # a live dev run wrote its report under the scratch dir and the pre_tool guard refused it: the env report path must reach vibe_guard.confine
        report = os.path.join(self.tmp, "reports", "report-x.md")
        seen = []
        real = vibe_guard.confine

        def spy(worktree, home, scratch=None, *rest):
            seen.append(rest[2].path if len(rest) > 2 else "")
            return real(worktree, home, scratch, *rest)

        with mock.patch.object(vibe_guard, "confine", side_effect=spy):
            self.run_mode("ok", env_extra={ENV_REPORT_FILE: report})
        self.assertEqual(seen, [report])

    def test_the_output_files_of_the_session_reach_the_pre_tool_hook_as_output_args(self):
        # a dev run whose task lists work-folder Outputs: each listed path must be an output= argument of the pre_tool hook in the session's hooks.toml
        outs = [os.path.join(self.tmp, "work", "notes.md"), os.path.join(self.tmp, "work", "other.md")]
        hooks = []
        real = vibe_guard.confine

        def spy(worktree, home, scratch=None, *rest):
            config = real(worktree, home, scratch, *rest)
            with open(os.path.join(os.path.dirname(config), vibe_guard.VIBE_HOOKS_NAME), encoding="utf-8") as f:
                hooks.append(f.read())
            return config

        with mock.patch.object(vibe_guard, "confine", side_effect=spy):
            self.run_mode("ok", env_extra={ENV_OUTPUT_FILES: os.pathsep.join(outs)})
        self.assertEqual(len(hooks), 1)
        for out in outs:
            self.assertIn(f"output={out}", hooks[0])

    def max_turns_of(self, prompt):
        pv.run(ROUTE, prompt, self.cwd, 30, {}, AGENT_TOOLS, shape=claude.usage, vibe_cmd=self.vibe, sleep=self.sleeps.append)
        argv = self.calls()[-1]["argv"]
        return argv[argv.index("--max-turns") + 1]

    def test_the_brief_turn_budget_caps_the_vibe_max_turns_below_the_route_row(self):
        # Contract: a brief `turns <= N` caps the route row's max_turns, never raises it; without the line the route row's cap applies.
        self.assertEqual(self.max_turns_of("mode=ok\nTest: x\nturns <= 12\nReply in 3 lines"), "12")
        self.assertEqual(self.max_turns_of("mode=ok\nturns <= 50\n"), "40", "a brief budget above the route row never raises the cap")
        self.assertEqual(self.max_turns_of("mode=ok\nno budget line\n"), "40")

    def test_read_dirs_are_added_read_only_beside_the_practices_folder(self):
        work = os.path.join(self.tmp, ".work")
        self.run_mode("ok", read_dirs=[work])
        argv = self.calls()[0]["argv"]
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "--add-dir"], [PRACTICES_DIR, TOOLS_DIR, work])

    def test_a_run_that_ends_without_a_final_answer_is_a_clean_failure(self):
        # the first live dev session used all its turns and never answered: the driver stopped with "dispatch was never reported"
        res = self.run_mode("noresult")
        self.assertTrue(res["clean_failure"])
        self.assertIn("without a final answer", res["error"])

    def test_a_stub_report_file_is_a_clean_failure_that_reruns_on_claude(self):
        # live project-x a182: the vibe report file was only `REPORT a182`; it ended BLOCKED "no clear verdict" and waited for the generic retry
        report = os.path.join(self.tmp, "reports", "report-a182.md")
        res = self.run_mode("stub", env_extra={ENV_REPORT_FILE: report})
        self.assertTrue(res["clean_failure"], res)
        self.assertIn("no VERDICT line", res["error"])

    def test_a_report_file_with_no_verdict_line_is_a_clean_failure_that_reruns_on_claude(self):
        report = os.path.join(self.tmp, "reports", "report-a133.md")
        res = self.run_mode("notes", env_extra={ENV_REPORT_FILE: report})
        self.assertTrue(res["clean_failure"], res)
        self.assertIn("no VERDICT line", res["error"])

    def test_a_missing_report_file_is_a_clean_failure_that_reruns_on_claude(self):
        report = os.path.join(self.tmp, "reports", "report-a133.md")
        res = self.run_mode("noreport", env_extra={ENV_REPORT_FILE: report})
        self.assertTrue(res["clean_failure"], res)
        self.assertIn("no VERDICT line", res["error"])

    def test_a_reply_with_no_verdict_line_is_kept_when_no_report_file_is_named(self):
        # plan-reviewer runs name no report file and carry the VERDICT in their report: the reply is not judged, so no rerun
        res = self.run_mode("noverdict")
        self.assertFalse(res["clean_failure"], res)
        self.assertIn("done, nothing to report", res["result"])

    def test_a_report_with_a_verdict_line_is_kept(self):
        # decoy: the report file carries `VERDICT: DONE` and the reply is the healthy `REPORT a133`, so it is not a clean failure
        report = os.path.join(self.tmp, "reports", "report-a133.md")
        res = self.run_mode("report", env_extra={ENV_REPORT_FILE: report})
        self.assertFalse(res["clean_failure"], res)
        self.assertIn("REPORT a133", res["result"])

    def test_a_stop_hook_notice_is_the_answer_of_the_run(self):
        """Seen live: the pre_llm hook's reason arrives as a journal `notice` entry ("Stopped the turn: ..."), not as an assistant message."""
        journal = json.dumps(
            [
                {"type": "message", "role": "assistant", "content": [{"type": "text", "text": "Step 4 refused. Trying step 5."}]},
                {
                    "type": "notice",
                    "level": "error",
                    "message": "Stopped the turn: vibe blocked: 5 tool calls were refused and not run (git push origin HEAD). Stopped.",
                    "detail": {"kind": "hook_run_completed", "scope": "pre_llm"},
                },
            ]
        )
        final, _ = vibe_journal.read_journal(journal)
        self.assertTrue(final.startswith("vibe blocked: 5 tool calls"), final)
        res = vibe_journal.with_journal({"usage": {}}, journal)
        self.assertTrue(res["result"].startswith("vibe blocked"))

    def test_a_run_stopped_on_blocked_approvals_is_a_clean_failure_with_the_reason(self):
        # the stop hook ends the run with an answer that starts with the mark: the role reruns on claude and the reason shows in the log
        res = self.run_mode("blocked")
        self.assertTrue(res["clean_failure"])
        self.assertTrue(res["error"].startswith("vibe blocked"), res["error"])

    def test_two_runs_get_two_private_homes(self):
        self.run_mode("ok")
        self.run_mode("ok")
        homes = [c["vibe_home"] for c in self.calls()]
        self.assertEqual(len(set(homes)), 2)

    def test_result_keys_are_claude_usage_plus_vibe_fields(self):
        res = self.run_mode("ok")
        expected = set(claude.usage({}).keys()) | {"provider", "model", "lp_calls", "clean_failure", "failure_kind", "denial_count", "cap_s", "refused"}
        self.assertEqual(set(res.keys()), expected)
        self.assertEqual(res["provider"], "vibe")
        self.assertEqual(res["model"], MISTRAL_LARGE)
        self.assertEqual(res["input"], 800)
        self.assertEqual(res["cache_read"], 200)
        self.assertEqual(res["output"], 100)
        self.assertFalse(res["clean_failure"])
        self.assertEqual(res["refused"], [])

    def test_lp_calls_counts_lp_nav_and_find(self):
        res = self.run_mode("lp")
        self.assertEqual(res["lp_calls"], 3)

    def test_argv_and_config_dir(self):
        res = self.run_mode("ok")
        self.assertFalse(res["error"])
        argv = self.calls()[0]["argv"]

        def val(flag):
            return argv[argv.index(flag) + 1]

        self.assertEqual(val("--model"), MISTRAL_LARGE)
        self.assertEqual(val("--thinking"), ROUTE["reasoning"])
        self.assertEqual(val("--max-turns"), "40")
        self.assertNotIn("--max-price", argv)  # turns and time bound a run, never money
        self.assertEqual(val("--time-limit"), "900")
        self.assertEqual(val("--workdir"), self.cwd)
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "--enabled-tools"], vibe_guard.enabled_tools(AGENT_TOOLS))
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "--add-dir"], [PRACTICES_DIR, TOOLS_DIR])
        call = self.calls()[0]
        self.assertTrue(
            call["vibe_home"].startswith(os.path.join(self.scratch, vibe_guard.VIBE_CONFIG_DIR)),
            "a private Vibe home of this session under the job scratch dir",
        )
        self.assertIn(vibe_guard.VIBE_CONFIG_NAME, call["files"])
        self.assertIn(vibe_guard.VIBE_HOOKS_NAME, call["files"], "Vibe reads its hooks from hooks.toml")
        self.assertFalse(os.path.exists(call["vibe_home"]), "the private home is removed when the run ends")

    def test_transient_failures_retry_then_clean_failure(self):
        retries, backoff = VIBE_RETRIES, VIBE_BACKOFF_S
        for mode in ("rate", "server", "network"):
            with self.subTest(mode=mode):
                self.log = os.path.join(self.tmp, f"calls-{mode}.jsonl")
                Path(self.log).write_text("", encoding="utf-8")
                self.sleeps.clear()
                fake = os.path.join(self.tmp, "fake_vibe.py")
                Path(fake).write_text(
                    FAKE_VIBE.format(log=self.log, conc=self.conc, reply=FAKE_REPLIES, reports=FAKE_REPORTS, report_env=ENV_REPORT_FILE), encoding="utf-8"
                )
                self.vibe = (sys.executable, "-I", fake)
                res = self.run_mode(mode)
                self.assertEqual(len(self.calls()), retries + 1)
                self.assertEqual(self.sleeps, [backoff] * retries)
                self.assertTrue(res["clean_failure"])
                self.assertIn("transient", res["error"])

    def test_the_time_cap_spans_the_retries_so_a_transient_failure_past_it_is_not_retried(self):
        # the cap is for the whole run: a transient failure on attempt 1 with 1 s of cap left and a 5 s backoff must not start a retry
        with mock.patch.object(pv, "VIBE_TIME_CAP_S", 1):
            res = pv.run(ROUTE, "mode=rate", self.cwd, 30, {}, AGENT_TOOLS, shape=claude.usage, vibe_cmd=self.vibe, sleep=self.sleeps.append, clock=lambda: 0.0)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.sleeps, [])
        self.assertTrue(res["clean_failure"])
        self.assertIn("transient", res["error"])

    def test_a_retry_gets_the_time_left_of_the_cap_not_the_full_cap(self):
        # the injected clock moves 0.5 s on each attempt: the retry's timeout is the cap less the time the first attempt took
        real, now, timeouts = pv._run_once, [0.0], []

        def timed(cmd, route, prompt, cwd, timeout, **kw):
            timeouts.append(timeout)
            now[0] += 0.5
            return real(cmd, route, prompt, cwd, timeout, **kw)

        with mock.patch.object(pv, "VIBE_TIME_CAP_S", 10), mock.patch.object(pv, "_run_once", side_effect=timed):
            res = self.run_mode("rate", clock=lambda: now[0])
        self.assertGreaterEqual(len(timeouts), 2, "a transient failure with time left retries")
        self.assertEqual(timeouts[0], 10)
        self.assertEqual(timeouts[1], 9.5)
        self.assertTrue(res["clean_failure"])

    def test_time_limit_is_stopped_not_error(self):
        res = self.run_mode("timelimit")
        self.assertEqual(res["stopped"], "time_limit")
        self.assertEqual(res["error"], "")
        self.assertFalse(res["clean_failure"])
        self.assertEqual(self.sleeps, [])

    def test_a_time_limit_reached_at_the_route_turn_cap_is_a_turn_cap(self):
        # the fake run took 4 steps: a route capped at 4 turns hit its turn cap, so the cut is a turn cap that reruns on claude
        res = pv.run(
            {**ROUTE, "max_turns": 4}, "mode=timelimit", self.cwd, 30, {}, AGENT_TOOLS, shape=claude.usage, vibe_cmd=self.vibe, sleep=self.sleeps.append
        )
        self.assertEqual(res["stopped"], "")
        self.assertTrue(res["clean_failure"])
        self.assertTrue(res["error"].startswith(VIBE_TURN_CAP_MARK), res["error"])
        self.assertIn("the turn cap of 4 turns", res["error"])
        self.assertNotIn("time limit", res["error"])

    def test_a_time_limit_below_the_route_turn_cap_stays_a_time_limit(self):
        res = pv.run(
            {**ROUTE, "max_turns": 5}, "mode=timelimit", self.cwd, 30, {}, AGENT_TOOLS, shape=claude.usage, vibe_cmd=self.vibe, sleep=self.sleeps.append
        )
        self.assertEqual(res["stopped"], "time_limit")
        self.assertFalse(res["clean_failure"])

    def test_a_run_past_the_time_cap_is_stopped_and_reruns_on_claude(self):
        with mock.patch.object(pv, "VIBE_TIME_CAP_S", 0.3):
            res = self.run_mode("hang")
        self.assertTrue(res["clean_failure"])
        self.assertIn("timed out", res["error"])
        self.assertEqual(self.sleeps, [])

    def test_a_time_limit_with_no_verdict_report_stays_time_limit_not_a_clean_failure(self):
        # a session cut at its time limit keeps the time_limit signal even when its report file has no VERDICT line yet
        report = os.path.join(self.tmp, "reports", "report-a145.md")
        res = self.run_mode("timelimit", env_extra={ENV_REPORT_FILE: report})
        self.assertEqual(res["stopped"], "time_limit")
        self.assertEqual(res["error"], "")
        self.assertFalse(res["clean_failure"])

    def test_crash_without_export_is_clean_failure(self):
        res = self.run_mode("crash")
        self.assertIn("boom", res["error"])
        self.assertTrue(res["clean_failure"])
        self.assertEqual(self.sleeps, [])

    def test_concurrency_capped_by_max_parallel(self):
        cap = VIBE_MAX_PARALLEL
        threads = [threading.Thread(target=self.run_mode, args=("concurrent",)) for _ in range(cap + 2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        marks = Path(self.conc).read_text(encoding="utf-8").split()
        running = peak = 0
        for m in marks:
            running += 1 if m == "+" else -1
            peak = max(peak, running)
        self.assertEqual(len(marks), 2 * (cap + 2))
        self.assertLessEqual(peak, cap)

    def test_diff_violation_is_blocked_not_clean(self):
        with mock.patch.object(pv.vibe_guard, "diff_check", return_value=["outside: x.py is not in the allowed set"]) as check:
            res = pv.run(
                ROUTE,
                "mode=ok",
                self.cwd,
                30,
                {},
                AGENT_TOOLS,
                shape=claude.usage,
                base="HEAD",
                allowed_paths=("a",),
                vibe_cmd=self.vibe,
                sleep=self.sleeps.append,
            )
        check.assert_called_once()
        self.assertTrue(res["error"].startswith("BLOCKED: "))
        self.assertIn("x.py", res["error"])
        self.assertFalse(res["clean_failure"])

    def test_api_key_never_in_argv_env_result_or_log(self):
        with mock.patch.dict(os.environ, {"MISTRAL_API_KEY": KEY}):
            env_extra = {"ROLE": "dev"}
            res = self.run_mode("ok", env_extra)
        self.assertNotIn(KEY, json.dumps(res))
        self.assertNotIn(KEY, json.dumps(env_extra))
        self.assertNotIn(KEY, json.dumps(self.calls()))
        self.assertNotIn(KEY, json.dumps(self.calls()[0]["argv"]))

    def test_child_env_is_allowlist_not_parent_environ(self):
        with mock.patch.dict(os.environ, {"GH_TOKEN": "ghp-FAKE-TOKEN", "CS_AMBIENT_TEST": "x"}):
            self.run_mode("ok", {"ROLE": "dev"})
        child = self.calls()[0]["env"]
        self.assertNotIn("GH_TOKEN", child)
        self.assertNotIn("CS_AMBIENT_TEST", child)
        self.assertIn("PATH", child)
        self.assertIn("HOME", child)
        self.assertEqual(child["ROLE"], "dev")

    def test_prompt_goes_in_a_file_not_on_the_command_line(self):
        res = self.run_mode("ok")
        self.assertFalse(res["error"])
        argv = self.calls()[0]["argv"]
        self.assertNotIn("-p", argv)
        self.assertNotIn("mode=ok", " ".join(argv))
        self.assertEqual(self.calls()[0]["mode"], "ok")

    def test_scratch_dir_in_the_vibe_home_is_clean_config_failure(self):
        with mock.patch.dict(os.environ, {ENV_SCRATCH_DIR: os.path.join(os.path.expanduser("~"), ".vibe", "scratch")}):
            res = self.run_mode("ok")
        self.assertTrue(res["clean_failure"])
        self.assertIn("vibe config", res["error"])
        self.assertFalse(os.path.exists(self.log))


class FailureKindTests(unittest.TestCase):
    def test_each_error_text_has_one_kind(self):
        from pipeline.configuration import VIBE_BLOCKED_MARK, VIBE_TURN_CAP_MARK

        cases = {
            "vibe timed out": "cap_timeout",
            "vibe config: boom": "config",
            "vibe did not start: x": "no_start",
            "vibe sign-in: expired": "sign_in",
            "vibe transient failure after 2 retries: 429": "transient",
            "vibe wrote no export": "no_export",
            "vibe report has no VERDICT line: stub": "no_verdict",
            "BLOCKED: diff touched x": "diff_violation",
            f"{VIBE_BLOCKED_MARK}: 5 refused": "blocked",
            f"{VIBE_TURN_CAP_MARK} (the turn cap)": "turn_cap",
            "vibe rc=1": "crash",
            "": "",
        }
        for text, kind in cases.items():
            self.assertEqual(pv.failure_kind(text), kind, text)

    def test_default_cap_is_above_every_route_time_limit(self):
        from pipeline.configuration import PROVIDER_ROUTES

        self.assertGreater(VIBE_TIME_CAP_S, max(r[-1] for r in PROVIDER_ROUTES))


class RemoveHomeTests(unittest.TestCase):
    def test_a_home_with_read_only_plugin_files_and_folders_is_removed(self):
        """Vibe writes read-only plugin files in read-only folders into its home; the old rmtree(ignore_errors) left every such home behind."""
        home = tracked_mkdtemp(prefix="vibe-home-test-")
        pkg = os.path.join(home, "logs", "plugins", "pkg")
        os.makedirs(pkg)
        Path(pkg, "plugin.json").write_text("{}")
        os.chmod(os.path.join(pkg, "plugin.json"), 0o444)
        os.chmod(pkg, 0o555)
        vibe_guard.remove_home(home)
        self.assertFalse(os.path.exists(home))


class RealShapeTests(unittest.TestCase):
    """The shapes of a real `vibe --output json` run (journal on stdout, export.json beside it), recorded 2026-12-01: the export has cached_input_tokens and no result or tool calls."""

    JOURNAL = json.dumps(
        [
            {"type": "message", "role": "user", "content": [{"type": "text", "text": "do it"}]},
            {"type": "effect", "detail": {"toolName": "file_system.bash", "input": {"command": "lp nav outline a.py"}}, "state": {"status": "completed"}},
            {
                "type": "effect",
                "detail": {"toolName": "file_system.bash", "input": {"command": "cat /etc/passwd"}},
                "state": {"status": "failed", "error": {"code": "tool_denied", "message": "denied"}},
            },
            {"type": "effect", "detail": {"toolName": "file_system.write_file", "input": {"filePath": "a.py"}}, "state": {"status": "completed"}},
            {"type": "message", "role": "assistant", "content": [{"type": "text", "text": "FINISHED"}]},
        ]
    )

    def test_journal_gives_the_final_text_and_the_tool_calls(self):
        final, calls = vibe_journal.read_journal(self.JOURNAL)
        self.assertEqual(final, "FINISHED")
        self.assertEqual([c["status"] for c in calls], ["completed", "denied", "completed"])
        self.assertEqual(calls[0]["command"], "lp nav outline a.py")

    def test_a_denial_record_keeps_its_command_and_denial_text(self):
        export = vibe_journal.with_journal({"result": "FINISHED"}, self.JOURNAL)
        res = pv._result({"model": "mistral-test"}, export, 1.0, "", False, "", dict)
        self.assertEqual(
            res["permission_denials"],
            [{"tool_name": "file_system.bash", "tool_input": {"command": "cat /etc/passwd"}, "reason": "denied"}],
        )

    def test_a_denied_write_keeps_its_path_in_the_denial_record(self):
        journal = json.dumps(
            [
                {
                    "type": "effect",
                    "detail": {"toolName": "file_system.write_file", "input": {"path": "notes/out.md", "content": "x"}},
                    "state": {"status": "failed", "error": {"code": "tool_denied", "message": "denied"}},
                },
            ]
        )
        export = vibe_journal.with_journal({"result": "FINISHED"}, journal)
        res = pv._result({"model": "mistral-test"}, export, 1.0, "", False, "", dict)
        self.assertEqual(
            res["permission_denials"],
            [{"tool_name": "file_system.write_file", "tool_input": {"command": "notes/out.md"}, "reason": "denied"}],
        )

    def test_a_denied_write_with_file_path_keeps_its_path_in_the_denial_record(self):
        journal = json.dumps(
            [
                {
                    "type": "effect",
                    "detail": {"toolName": "file_system.write_file", "input": {"file_path": "notes/out.md", "content": "x"}},
                    "state": {"status": "failed", "error": {"code": "tool_denied", "message": "denied"}},
                },
            ]
        )
        export = vibe_journal.with_journal({"result": "FINISHED"}, journal)
        res = pv._result({"model": "mistral-test"}, export, 1.0, "", False, "", dict)
        self.assertEqual(
            res["permission_denials"],
            [{"tool_name": "file_system.write_file", "tool_input": {"command": "notes/out.md"}, "reason": "denied"}],
        )

    def test_not_json_gives_nothing(self):
        self.assertEqual(vibe_journal.read_journal("not json"), ("", []))
        self.assertEqual(vibe_journal.read_journal('{"a": 1}'), ("", []))

    def test_export_without_result_takes_the_journal_and_counts_lp_and_denials(self):
        export = {"usage": {"input_tokens": 1000, "cached_input_tokens": 600, "output_tokens": 50}, "steps": 3, "cost_usd": 0.0}
        route = {"model": MISTRAL_LARGE, "provider": "vibe"}
        res = pv._result(route, vibe_journal.with_journal(export, self.JOURNAL), 1.0, "", False, "", claude.usage)
        self.assertEqual(res["result"], "FINISHED")
        self.assertEqual(res["lp_calls"], 1)
        self.assertEqual(len(res["denials"]), 1)
        self.assertEqual(res["cache_read"], 600)
        self.assertEqual(res["input"], 400)


class VibeOptionsTests(unittest.TestCase):
    def test_the_defaults_are_the_run_defaults_and_an_unknown_keyword_raises(self):
        opts = pv.VibeOptions(shape=dict)
        self.assertIsNone(opts.base)
        self.assertEqual(opts.allowed_paths, ())
        self.assertFalse(opts.allow_claude)
        self.assertIsNone(opts.vibe_cmd)
        self.assertEqual(opts.read_dirs, ())
        unknown: dict[str, Any] = {"no_such_option": 1}
        with self.assertRaises(TypeError):
            pv.VibeOptions(shape=dict, **unknown)


if __name__ == "__main__":
    unittest.main()
