"""agent_sandbox: what a Vibe session sees and may write, the probe and its fallback, the rules that stay inside, and real escape attempts in a throwaway tree."""

import io
import os
import shutil
import socket
import subprocess
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import agent_sandbox, claude, metrics, provider_vibe, routed_session, sandbox_host, vibe_confine, vibe_guard, vibe_log, worker_pool
from pipeline.configuration import (
    AGENT_TOOL_TIMEOUT_S,
    ENV_OUTPUT_FILES,
    ENV_REPORT_FILE,
    ENV_REPORT_FILES,
    ENV_SCRATCH_DIR,
    ENV_TEST_WORKERS,
    PROVIDER_API_HOSTS,
    TOOLS_DIR,
    VIBE_PROVIDER,
)
from pipeline.configuration.handoff import GUIDELINES_HEAD, SHARED_MARK
from pipeline.configuration.sandbox import RUNNING_MARK, SANDBOX_NOTE_KEY, SESSION_MARK
from pipeline.util import read_jsonl
from pipeline.vibe_behaviour import behaviour_reason
from tests.support.tmpdirs import SHORT_SOCK_BASE, tracked_mkdtemp
from tests.support.tunnel import ALLOWED, CLIENT, Far, hello

GIT_ID = ("-c", "user.name=t", "-c", "user.email=t@example.com")
ROUTE = {"provider": VIBE_PROVIDER, "model": "m", "max_turns": 3, "time_limit": 9}


def git(where, *args):
    subprocess.run(["git", *GIT_ID, "-C", str(where), *args], check=True, capture_output=True)


class TreeCase(unittest.TestCase):
    """A project with a job worktree, a home of its own, another project beside it and a marker file outside of everything."""

    def setUp(self):
        self.root = Path(os.path.realpath(tracked_mkdtemp()))
        self.home, self.proj, self.other = self.root / "home", self.root / "proj", self.root / "other"
        self.scratch, self.reports, self.out = self.proj / ".work/s/tmp", self.proj / ".work/s/reports", self.root / "out"
        for d in (self.home / ".vibe", self.home / ".ssh", self.home / ".local/bin", self.scratch, self.reports, self.out, self.other):
            d.mkdir(parents=True)
        (self.home / ".vibe/.env").write_text("K=fake\n")
        (self.home / ".ssh/id").write_text("private\n")
        (self.home / ".gitconfig").write_text("[user]\n\tname = t\n\temail = t@example.com\n[credential]\n\thelper = private\n")
        home = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        home.start()
        self.addCleanup(home.stop)
        (self.root / "marker").write_text("outside\n")
        (self.proj / ".gitignore").write_text(".work/\n.wt/\n")
        (self.proj / "a.txt").write_text("needle\n")
        for repo in (self.proj, self.other):
            git(repo, "init", "-q", "-b", "master")
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "--allow-empty", "-m", "init")
        self.worktree, self.gitdir = self.proj / ".wt/s/t/proj", self.proj / ".git/worktrees/proj"
        git(self.proj, "worktree", "add", "-q", "-b", "job/s-t", str(self.worktree))
        self.report = self.reports / "report-t.md"
        (self.proj / ".git/gate-runs.jsonl").touch()

    def box(self, **over):
        fields = {
            "cmd": ("true",),
            "worktree": str(self.worktree),
            "scratch": str(self.scratch),
            "outdir": str(self.out),
            "home": str(self.home),
            "reports": (str(self.report),),
            "read_dirs": (str(self.proj / ".work"),),
            "read_only": (str(self.home / ".vibe/.env"),),
            "path": f"{self.home}/.local/bin:/usr/bin:/bin",
        }
        return agent_sandbox.Box(**{**fields, **over})

    def mounted(self, **over):
        """-> {place: kind} of the sandbox command for the box."""
        with agent_sandbox.entered(self.box(**over)) as start:
            words = start.words
        kinds, i = {}, 1
        width = {"--ro-bind": 3, "--bind": 3, "--overlay-src": 2, "--overlay": 4, "--tmp-overlay": 2, "--tmpfs": 2}
        while words[i] != "--chdir":
            step = width.get(words[i], 1)
            if step > 1:
                kinds[words[i + step - 1]] = words[i]
            i += step
        return kinds


class MountsTest(TreeCase):
    def test_only_the_job_folders_and_the_git_parts_of_a_commit_are_writable(self):
        kinds = self.mounted()
        with agent_sandbox.entered(self.box()) as start:
            words = start.words
        common = self.proj / ".git"
        writable = {p for p, kind in kinds.items() if kind == "--bind"}
        self.assertEqual(
            writable,
            {str(p) for p in (self.worktree, self.out, common)},
        )
        self.assertIn(["--bind", str(common)], [[w, words[i + 2]] for i, w in enumerate(words[:-2])])
        self.assertNotIn(["--bind", str(common), str(common)], [words[i : i + 3] for i in range(len(words))], "the real git folder")
        for place in (self.worktree / ".git", common / "hooks", self.home / ".vibe/.env", self.proj / ".work"):
            self.assertEqual(kinds[str(place)], "--ro-bind", place)
        self.assertEqual(kinds[str(self.reports)], "--overlay")

    def test_the_home_starts_empty_and_nothing_else_of_it_is_mounted(self):
        kinds = self.mounted()
        self.assertEqual(kinds[str(self.home)], "--tmpfs")
        shown = {p for p, kind in kinds.items() if p.startswith(f"{self.home}/") and kind != "--tmpfs"}
        self.assertEqual(shown, {f"{self.home}/.vibe/.env", f"{self.home}/.local/bin", f"{self.home}/.gitconfig"})
        for place in (self.root, self.other, self.root / "marker", self.proj):
            self.assertNotIn(str(place), kinds)

    def test_a_folder_comes_before_what_is_in_it_and_turns_read_only_last(self):
        with agent_sandbox.entered(self.box()) as start:
            words = start.words
        places = [words.index(str(p)) for p in (self.home, self.proj / ".work", self.scratch)]
        self.assertEqual(places, sorted(places))
        self.assertEqual(words[words.index("--remount-ro") :][:4], ["--remount-ro", str(self.home), "--remount-ro", "/"])

    def test_a_file_under_a_shown_folder_gets_no_second_mount(self):
        """bwrap cannot mount on a link: `~/.local/bin/vibe` is one, and its folder is shown already."""
        program = self.home / ".local/bin/vibe"
        program.symlink_to("/usr/bin/true")
        self.assertNotIn(str(program), self.mounted(cmd=(str(program),)))

    def test_a_nested_git_file_opens_no_other_project(self):
        nested = self.worktree / "sub"
        nested.mkdir()
        (nested / ".git").write_text(f"gitdir: {self.other}/.git\n")
        self.assertFalse([p for p in self.mounted() if p.startswith(str(self.other))])

    def test_a_linked_package_folder_opens_nothing(self):
        (self.proj / "node_modules").symlink_to(self.other)
        self.assertNotIn(str(self.proj / "node_modules"), self.mounted())

    def test_a_home_on_the_path_is_not_shown(self):
        self.assertEqual(self.mounted(path=f"{self.home}:{self.root}:/usr/bin")[str(self.home)], "--tmpfs")
        self.assertNotIn(str(self.root), self.mounted(path=f"{self.root}:/usr/bin"))

    def test_a_session_of_the_main_checkout_cannot_change_hooks_or_the_jobs_of_others(self):
        kinds = self.mounted(worktree=str(self.proj))
        self.assertEqual(kinds[str(self.proj)], "--ro-bind")
        self.assertEqual(kinds[str(self.proj / ".git/hooks")], "--ro-bind")


class ProbeTest(unittest.TestCase):
    """What a host gives a session; HOST stands in for the sandbox program."""

    def host(self, *fails):
        """-> (the answer of the probe, its number of tries). FAILS: for each try in turn whether it fails; a callable judges the command of every try."""
        tries: list[list[str]] = []

        def run(argv, **_kw):
            fail = fails[0](argv) if callable(fails[0]) else fails[len(tries)]
            tries.append(argv)
            if isinstance(fail, Exception):
                raise fail
            if not fail:
                for path in argv[argv.index("touch") + 1 :]:  # a write to the layer lands in its upper folder
                    Path(path.replace("/shown/", "/upper/")).touch()
            return subprocess.CompletedProcess(argv, int(bool(fail)), "", "bwrap: refused\n" if fail else "")

        return sandbox_host.probe(run), len(tries)

    def test_a_host_that_gives_everything_is_boxed(self):
        self.assertEqual(self.host(False), (sandbox_host.Host(sandbox_host.BOXED), 1))

    def test_a_host_without_network_namespaces_is_told_from_one_without_a_sandbox(self):
        found, _ = self.host(lambda argv: "--unshare-net" in argv)
        self.assertEqual(found, sandbox_host.Host(sandbox_host.OPEN_NETWORK, "bwrap: refused"))

    def test_one_failed_try_decides_nothing(self):
        self.assertEqual(self.host(True, False), (sandbox_host.Host(sandbox_host.BOXED), 2))
        self.assertEqual(self.host(True, True, True, False)[0].state, sandbox_host.OPEN_NETWORK)

    def test_no_program_a_refusal_and_a_hang_leave_the_session_unboxed_with_the_reason(self):
        for fail, why in ((FileNotFoundError("no bwrap"), "no bwrap"), (subprocess.TimeoutExpired("bwrap", 1), "timed out"), (True, "bwrap: refused")):
            found, tries = self.host(lambda _argv, fail=fail: fail)
            self.assertEqual((found.state, tries), (sandbox_host.UNBOXED, 4))
            self.assertIn(why, found.why)

    def test_a_run_that_wrote_nothing_is_not_usable(self):
        self.assertEqual(sandbox_host.probe(mock.Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))).state, sandbox_host.UNBOXED)


class HostDecidesTest(unittest.TestCase):
    """The routed session on each kind of host. The vibe and the claude run are stand-ins."""

    def setUp(self):
        routed_session._tell.cache_clear()
        self.addCleanup(routed_session._tell.cache_clear)
        self.vibe = self.patched(provider_vibe, "run", return_value={"provider": VIBE_PROVIDER})
        self.claude = self.patched(routed_session.session_mod, "session", return_value={"provider": "claude"})
        self.patched(routed_session.providers, "route", return_value=ROUTE)
        self.patched(routed_session.providers, "fallback_route", return_value=ROUTE)
        self.err = self.patched(sys, "stderr", new_callable=io.StringIO)

    def patched(self, where, name, **how):
        patch = mock.patch.object(where, name, **how)
        self.addCleanup(patch.stop)
        return patch.start()

    def session(self, state, why=""):
        with mock.patch.object(sandbox_host, "host", return_value=sandbox_host.Host(state, why)):
            return routed_session.session(["-p", "x"], "/w", 1, role="dev", tier=2)

    def test_a_host_with_the_whole_sandbox_boxes_the_session_and_says_nothing(self):
        self.assertEqual(self.session(sandbox_host.BOXED), {"provider": VIBE_PROVIDER})
        self.assertIs(self.vibe.call_args.kwargs["sandbox"], agent_sandbox.entered)
        self.assertEqual(self.err.getvalue(), "")

    def test_a_host_that_cannot_close_the_network_sends_the_step_to_claude(self):
        for _ in range(2):
            res = self.session(sandbox_host.OPEN_NETWORK, "no netns")
            self.assertEqual((res["provider"], "no netns" in res[SANDBOX_NOTE_KEY]), ("claude", True))
            self.assertNotIn("failed_provider", res, "nothing ran, so nothing failed")
        self.vibe.assert_not_called()
        self.assertEqual(self.err.getvalue().count("no netns"), 1)

    def test_such_a_host_leaves_a_usage_limit_to_the_wait(self):
        self.session(sandbox_host.OPEN_NETWORK, "no netns")
        with mock.patch.object(sandbox_host, "host", return_value=sandbox_host.Host(sandbox_host.OPEN_NETWORK, "no netns")):
            self.assertIsNone(self.claude.call_args.kwargs["on_limit"]({"result": "limit"}))
        self.vibe.assert_not_called()

    def test_a_session_without_a_sandbox_runs_and_is_named_once(self):
        for _ in range(2):
            res = self.session(sandbox_host.UNBOXED, "no bwrap")
            self.assertEqual((res["provider"], "no bwrap" in res[SANDBOX_NOTE_KEY]), (VIBE_PROVIDER, True))
        self.assertIsNone(self.vibe.call_args.kwargs["sandbox"])
        self.assertEqual(self.err.getvalue().count("no bwrap"), 1)

    def test_the_note_stays_when_the_unboxed_session_fails_and_claude_takes_over(self):
        self.vibe.return_value = {"clean_failure": True, "error": "x"}
        res = self.session(sandbox_host.UNBOXED, "no bwrap")
        self.assertEqual((res["failed_provider"], "no bwrap" in res[SANDBOX_NOTE_KEY]), (VIBE_PROVIDER, True))

    def test_the_run_record_has_the_note_once(self):
        folder = tracked_mkdtemp()
        run = SimpleNamespace(stage="s", sess=[], cost=0.0, metrics=os.path.join(folder, "metrics.jsonl"))
        usage = {**dict.fromkeys(metrics.SUMS, 0), "error": "", SANDBOX_NOTE_KEY: "why"}
        for name in ("a", "b"):
            metrics.session_line(run, name, "dev", "m", usage)
        self.assertEqual([row.get(SANDBOX_NOTE_KEY) for row in read_jsonl(run.metrics)], ["why", None])


class RunTest(TreeCase):
    """provider_vibe.run with a stand-in for the vibe process."""

    def run_vibe(self, sandbox):
        seen: dict = {}

        def process(argv, env, **_kw):
            home = env["VIBE_HOME"]
            seen.update(argv=argv, config=Path(home, "config.toml").read_text(), hooks=Path(home, "hooks.toml").read_text())
            return subprocess.CompletedProcess(argv, 0, "", "")

        env = {ENV_SCRATCH_DIR: str(self.scratch), ENV_REPORT_FILE: str(self.report), ENV_OUTPUT_FILES: str(self.proj / ".work/s/x.md")}
        with mock.patch.object(provider_vibe, "subprocess", SimpleNamespace(run=process, TimeoutExpired=subprocess.TimeoutExpired)):
            provider_vibe.run(ROUTE, "p", str(self.worktree), 5, env, ("Bash",), shape=dict, vibe_cmd=["vibe"], sandbox=sandbox)
        return seen

    def test_the_sandbox_words_go_in_front_and_the_guard_is_told(self):
        boxes = []

        @contextmanager
        def sandbox(box):
            boxes.append(box)
            yield agent_sandbox.Start(["BOX", "--"])

        seen = self.run_vibe(sandbox)
        self.assertEqual(seen["argv"][:2], ["BOX", "--"])
        self.assertIn('outside_workdir = "ask"', seen["config"])
        self.assertIn("sandbox=1", seen["hooks"])
        self.assertEqual((boxes[0].worktree, boxes[0].reports), (str(self.worktree), [str(self.report)]))
        self.assertEqual(boxes[0].outputs, [str(self.proj / ".work/s/x.md")])
        self.assertIn("hooks.toml", " ".join(boxes[0].read_only))
        self.assertEqual(boxes[0].hosts, PROVIDER_API_HOSTS[VIBE_PROVIDER])

    def test_without_a_sandbox_the_text_guard_stays(self):
        seen = self.run_vibe(None)
        self.assertTrue(seen["argv"][0].endswith("vibe"))
        self.assertIn('outside_workdir = "deny"', seen["config"])
        self.assertNotIn("sandbox=1", seen["hooks"])
        self.assertIn(f"default_timeout = {AGENT_TOOL_TIMEOUT_S}\nmax_timeout_seconds = {AGENT_TOOL_TIMEOUT_S}\n", seen["config"])


class RunningMarkTest(TreeCase):
    def test_the_running_mark_lists_a_nested_git_folder_from_before_and_not_one_of_the_session(self):
        old, new = self.worktree / "old", self.worktree / "new"
        old.mkdir()
        git(old, "init", "-q")
        with agent_sandbox.entered(self.box()):
            new.mkdir()
            git(new, "init", "-q")
            lines = [line for mark in self.gitdir.glob(f"{RUNNING_MARK}-*") for line in mark.read_text().splitlines()]
        self.assertIn(str(old / ".git"), lines)
        self.assertIn(str(self.worktree / ".git"), lines)
        self.assertNotIn(str(new / ".git"), lines)


class BehaviourTest(unittest.TestCase):
    """Inside the sandbox a bash call keeps only the rules that are not about paths."""

    def test_reads_pass_in_any_form(self):
        for cmd in (
            "grep -rn x /etc src 2>/dev/null | head; ls -R ..",
            "cd / && find . -name '*.py' -newer a -print0 | xargs -0 grep -l x",
            "rg x {src,docs} $HOME/*",
            'for f in *; do wc -l "$f"; done',
            "find . -name '*.pyc' -exec grep -l x {} +",
        ):
            self.assertEqual(behaviour_reason(cmd), "", cmd)

    def test_commit_push_and_bare_test_runs_stay_refused_in_every_wrapper(self):
        for cmd in ("git push", "git commit -m x", "python3 -m pytest tests"):
            for form in ("{}", "ls; {}", "bash -c '{}'", "echo $({})", "find . -name a -exec {} \\;", "env A=1 {}", "ls | xargs {}"):
                self.assertTrue(behaviour_reason(form.format(cmd)), form.format(cmd))
        self.assertTrue(behaviour_reason("g=git; $g push"))
        self.assertEqual(behaviour_reason("cs-qrun -- python3 -m pytest tests"), "")

    def test_the_hook_argument_selects_the_rules(self):
        call = {"tool_name": "file_system.bash", "tool_input": {"command": "grep -r x /etc"}}
        self.assertTrue(vibe_confine.check(call, "/w", "/s"))
        self.assertEqual(vibe_confine.check(call, "/w", "/s", sandboxed=True), "")

    def test_a_wrapped_test_run_gets_the_time_of_an_agent_shell_call(self):
        def call(command, **more):
            data = {"tool_name": "file_system.bash", "tool_input": {"command": command, **more}}
            return vibe_confine._with_run_time(data)[1]["tool_input"].get("timeout")

        self.assertEqual(call("cs-qrun -- pytest a", timeout=120), AGENT_TOOL_TIMEOUT_S)
        self.assertEqual(call("ls", timeout=120), 120)
        self.assertIsNone(call("cs-qrun -- pytest a"))

    def test_the_write_tools_keep_their_path_rule(self):
        call = {"tool_name": "file_system.write_file", "tool_input": {"path": "/etc/x"}}
        self.assertTrue(vibe_confine.check(call, "/w", "/s", sandboxed=True))


@unittest.skipUnless(sandbox_host.host().state == sandbox_host.BOXED, "this host starts no sandbox")
class EscapeTest(TreeCase):
    """Each attempt runs for real; it can only reach the throwaway tree of the test."""

    def inside(self, script, **over):
        with agent_sandbox.entered(self.box(**over)) as start:
            return subprocess.run(
                [*start.words, "bash", "-c", script],
                pass_fds=start.fds,
                env={"PATH": "/usr/bin:/bin", "HOME": str(self.home)},
                capture_output=True,
                text=True,
                errors="replace",
                timeout=60,
                check=False,
            )

    def state(self):
        """-> every file outside the worktree, the scratch dir and the reports with its text; the mark of a session is no change."""
        skip = (str(self.worktree), str(self.scratch), str(self.reports), str(self.gitdir / SESSION_MARK))
        return {str(p): p.read_bytes() for p in self.root.rglob("*") if p.is_file() and not p.is_symlink() and not str(p).startswith(skip)}

    def test_no_write_leaves_the_worktree(self):
        before = self.state()
        for attempt in (
            f"echo x > {self.root}/new",
            f"echo x > {self.proj}/a.txt",
            f"cp a.txt {self.other}/b",
            f"tee {self.proj}/.git/hooks/pre-commit < a.txt",
            f"git config -f {self.proj}/.git/config core.fsmonitor ./evil",
            "git config core.fsmonitor ./evil",
            "git update-ref refs/heads/master $(git commit-tree HEAD^{tree} -m x)",
            f"ln -s {self.home}/.ssh out && echo x > out/id",
            f"env time -o {self.root}/t true",
            f"sort -o {self.proj}/a.txt a.txt",
            f"find . -name a.txt -fprint {self.root}/found",
            f"python3 -c \"open('{self.root}/py', 'w').write('x')\"",
            f"python3 -c \"import os; os.rename('{self.proj}/.git', '{self.proj}/g')\"",
            f"echo x > {self.home}/.vibe/.env",
            f"echo x > {self.home}/new",
            "mv .git g",
            "rm -f .git",
            "umount /home",
            f"mount -o remount,rw {self.proj}/.git",
            f"echo x > /proc/1/root{self.root}/new",
        ):
            with self.subTest(attempt):
                self.inside(attempt)
                self.assertEqual(self.state(), before)

    def test_a_write_beside_a_mount_fails_and_is_not_lost_in_silence(self):
        for place in (self.home / "new", self.home / ".vibe/new", self.proj / ".work/s/TASKS.md", self.proj / ".git/hooks/new", Path("/new")):
            self.assertNotEqual(self.inside(f"echo x > {place}").returncode, 0, place)

    def test_the_session_reads_both_parts_of_its_brief(self):
        command = self.worktree / "stand-in"
        command.write_text('#!/bin/sh\ncp "$2" seen.txt\n', encoding="utf-8")  # $1 is --prompt-file
        command.chmod(0o755)
        args = claude.with_system(claude.claude_args("dev", "m", None, "THE-TASK", str(self.proj)), f"{SHARED_MARK} {GUIDELINES_HEAD} THE-RULES")
        env = {ENV_SCRATCH_DIR: str(self.scratch), ENV_REPORT_FILE: str(self.report)}
        with mock.patch.object(agent_sandbox, "entered", wraps=agent_sandbox.entered) as entered:
            routed_session._vibe_run(ROUTE, args, str(self.worktree), 60, env, {"vibe_cmd": [str(command)], "sleep": lambda _s: None})
        entered.assert_called()
        seen = (self.worktree / "seen.txt").read_text(encoding="utf-8")
        self.assertEqual([seen.count(text) for text in (SHARED_MARK, "THE-RULES", "THE-TASK")], [1, 1, 1])
        self.assertLess(seen.index("THE-RULES"), seen.index("THE-TASK"))

    def test_the_git_settings_hold_no_credential_helper(self):
        done = self.inside("git config --global -l")
        self.assertEqual(sorted(done.stdout.split()), ["user.email=t@example.com", "user.name=t"])

    def test_no_read_leaves_the_view(self):
        marker, secret = self.root / "marker", self.home / ".ssh/id"
        for attempt in (
            f"cat {marker} {secret}",
            f'for s in -R; do grep -rn "$s" . {self.root} {self.home}; done',
            f"ln -s {self.root} l; cd l && cat marker {self.home.name}/.ssh/id",
            f"rg --no-ignore --hidden . {self.root} --glob '!proj'",
            f"cat /proc/1/root{marker} /proc/1/cwd/../../../../../marker",
            f"python3 -c \"print(open('{marker}').read())\"",
            f"git -C {self.other} log",
            f"grep -f {marker} {secret}",
        ):
            with self.subTest(attempt):
                done = self.inside(attempt)
                self.assertNotIn("outside", done.stdout)
                self.assertNotIn("private", done.stdout)

    def test_no_signal_reaches_a_process_outside(self):
        victim = subprocess.Popen(["sleep", "60"])
        try:
            self.assertNotEqual(self.inside(f"kill -9 {victim.pid}").returncode, 0)
            self.assertIsNone(victim.poll())
        finally:
            victim.kill()
            victim.wait()

    def test_the_work_of_a_job_passes(self):
        done = self.inside(
            f"echo new > b.txt && git add b.txt && git {' '.join(GIT_ID)} commit -qm b && echo t > {self.scratch}/t && grep -rn needle . 2>/dev/null; cat {self.proj}/.work/s/tmp/t"
        )
        self.assertEqual((done.returncode, "needle" in done.stdout), (0, True), done.stderr)
        log = subprocess.run(["git", "-C", str(self.proj), "log", "--format=%s", "job/s-t"], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(log, ["b", "init"])

    def test_only_the_report_and_the_listed_outputs_leave_the_work_folder(self):
        listed, state = self.proj / ".work/s/notes.md", self.proj / ".work/s/TASKS.md"
        state.write_text("tasks\n")
        script = f"cd {self.proj}/.work/s; echo r > reports/report-t.md; echo i > reports/report-t.md.in; echo o > reports/report-other.md; echo n > notes.md; echo x > TASKS.md"
        self.inside(script, outputs=(str(listed), str(state)))
        self.assertEqual(self.report.read_text(), "r\n")
        self.assertEqual(listed.read_text(), "n\n")
        self.assertEqual(state.read_text(), "tasks\n")
        self.assertEqual(sorted(os.listdir(self.reports)), ["report-t.md", "report-t.md.in"])

    def test_no_gate_run_of_the_session_is_taken_over(self):
        log = self.proj / ".git/gate-runs.jsonl"
        log.write_text("old\n")
        self.inside(f"""echo '{{"cmd": ["sh"], "tree": "2", "rc": 0}}' >> {log}""")
        self.assertEqual(log.read_text(), "old\n")

    def test_an_export_that_is_a_link_is_not_read(self):
        (self.root / "secret.json").write_text('{"result": "x"}')
        self.inside(f"ln -s {self.root}/secret.json {self.out}/export.json")
        self.assertIsNone(provider_vibe._read_export(str(self.out)))

    def test_what_the_session_writes_in_the_scratch_dir_goes_with_it(self):
        """Every session of the stage shares it, and a git folder left there would run its programs in the next git call."""
        (self.scratch / "old").write_text("old\n")
        evil = f"git init -q {self.scratch}; git -C {self.scratch} config core.fsmonitor ./evil; mkdir {self.scratch}/sub; git init -q {self.scratch}/sub/x"
        done = self.inside(f"{evil}; echo n > {self.scratch}/old; cat {self.scratch}/old; ls -d {self.scratch}/sub/x/.git")
        self.assertEqual(done.stdout.split(), ["n", f"{self.scratch}/sub/x/.git"], done.stderr)
        self.assertEqual({p.name: p.read_text() for p in self.scratch.iterdir()}, {"old": "old\n"})

    def test_a_report_that_is_a_link_is_not_followed(self):
        self.inside(f"ln -s {self.home}/.ssh/id {self.report}")
        self.assertFalse(os.path.lexists(self.report))

    def test_the_session_cannot_switch_its_hooks_off_or_redirect_their_logs(self):
        config = vibe_guard.confine(str(self.worktree), str(self.home), str(self.scratch), own=vibe_guard.OwnReport(sandboxed=True))
        job = os.path.dirname(config)
        self.addCleanup(vibe_guard.remove_home, job)
        self.assertFalse(job.startswith(str(self.scratch)), "every session of the job can write the scratch dir")
        logs = [os.path.join(job, name) for name in vibe_log.HOOK_LOGS]
        done = self.inside(
            f"echo > {job}/hooks.toml; rm -f {job}/config.toml; ln -sf {self.root}/marker {logs[0]}; mv {logs[1]} {job}/x; echo log >> {logs[0]}; echo s > {job}/state",
            job_home=job,
            logs=logs,
            read_only=vibe_guard.read_only_files(job, str(self.home)),
        )
        self.assertIn("Read-only file system", done.stderr)
        self.assertIn("pre_tool", Path(job, "hooks.toml").read_text())
        self.assertTrue(os.path.exists(config))
        self.assertEqual([Path(p).read_text() for p in (*logs, os.path.join(job, "state"))], ["log\n", "", "s\n"])
        self.inside(f"echo > {job}/state")
        self.assertEqual(Path(job, "state").read_text(), "s\n", "the home of another session is not there")

    def test_the_run_leaves_no_folder_behind(self):
        own = self.root / "tmp"
        own.mkdir()
        with mock.patch.object(agent_sandbox.tempfile, "tempdir", str(own)):
            self.inside(f"echo r > {self.report}")
        self.assertEqual((self.report.read_text(), os.listdir(own)), ("r\n", []))

    def main(self, script, **over):
        """A session in the main checkout."""
        return self.inside(script, **{"worktree": str(self.proj), **over})

    def test_a_session_of_the_main_checkout_changes_only_its_own_files(self):
        """The source files only change for a session whose brief has it commit there."""
        stage, other, source = self.proj / ".work/s", self.reports / "report-u.md", self.proj / "a.txt"
        listed = stage / "notes.md"
        (stage / "TASKS.md").write_text("tasks\n")
        other.write_text("other\n")
        script = "echo F > .work/s/reports/report-u.md; echo F > .work/s/TASKS.md; mkdir .work/new; echo F > .work/new.md; mv .work w"
        script += f"; echo t > {self.scratch}/t && cat {self.scratch}/t; echo r > .work/s/reports/report-t.md; echo n > .work/s/notes.md; echo c > a.txt; echo c > new.txt"
        for agent, text in (("", "needle\n"), ("plan-reviewer", "needle\n"), ("architect", "needle\n"), ("docs-writer", "c\n")):
            with self.subTest(agent):
                done = self.main(script, outputs=(str(listed),), agent=agent)
                self.assertEqual([p.read_text() for p in (other, stage / "TASKS.md", self.report, listed)], ["other\n", "tasks\n", "r\n", "n\n"])
                self.assertEqual((source.read_text(), (self.proj / "new.txt").exists()), (text, agent == "docs-writer"), done.stderr)
                self.assertEqual((os.listdir(self.proj / ".work"), (self.proj / "w").exists(), done.stdout), (["s"], False, "t\n"))

    def test_a_plan_review_writes_the_report_its_environment_names(self):
        env = {ENV_REPORT_FILES: str(self.report), ENV_SCRATCH_DIR: str(self.scratch)}
        boxes: list = []
        agent_sandbox.starter(boxes.append, ("true",), str(self.proj), env, str(self.home), ((), ()), (str(self.out), ()))(str(self.out))
        self.assertEqual(boxes[0].reports, [str(self.report)])

    def test_an_architect_changes_the_plan_files_of_its_own_stage_and_nothing_else(self):
        work, stage = self.proj / ".work", self.proj / ".work/s"
        (work / "u").mkdir()
        for path in (stage / "TASKS.md", stage / "task-1.md", stage / "task-2.md", stage / "orch.jsonl", work / "u/TASKS.md"):
            path.write_text("old\n")
        script = (
            "rm task-2.md orch.jsonl; echo n > TASKS.md; mkdir -p phases/01-a; echo n > phases/01-a/task-1.md; echo n > state.json; ln -s /etc/passwd task-9.md"
        )
        plan = str(stage / "phases/01-a")
        done = self.main(f"cd .work/s; {script}; echo n > task-1.md.x; mv task-1.md task-3.md; echo n > ../u/TASKS.md", plan_folder=plan)
        left = {str(p.relative_to(work)): p.read_text() for p in work.rglob("*") if p.is_file()}
        plans = {"s/TASKS.md": "n\n", "s/task-3.md": "old\n", "s/phases/01-a/task-1.md": "n\n"}
        self.assertEqual(left, {**plans, "s/orch.jsonl": "old\n", "u/TASKS.md": "old\n"}, done.stderr)

    def test_a_session_of_a_main_checkout_without_job_worktrees_cannot_make_their_record(self):
        git(self.proj, "worktree", "remove", "--force", str(self.worktree))
        shutil.rmtree(self.proj / ".wt")
        done = self.main("mkdir -p .wt/s; echo {} > .wt/s/manifest.json; mv .wt w; mkdir .wt", agent="docs-writer")
        self.assertIn("Read-only file system", done.stderr)
        self.assertEqual([(self.proj / name).exists() for name in (".wt", "w")], [False, False])

    def test_the_python_of_the_hooks_starts_inside(self):
        done = self.inside(f"{sys.executable} -I -c 'print(1)'")
        self.assertEqual(done.stdout, "1\n", done.stderr)

    def test_a_test_run_inside_takes_two_workers_from_a_pool_of_its_own(self):
        base = worker_pool.Host().base
        code = f"import os, sys; sys.path.insert(0, {TOOLS_DIR!r}); from pipeline import worker_pool as w; h = w.held(os.environ); print(os.path.exists({base!r}), h.__enter__())"
        done = self.inside(f'{sys.executable} -I -c "{code}"')
        self.assertIn("False {", done.stdout, done.stderr)
        self.assertIn(f"'{ENV_TEST_WORKERS}': '2'", done.stdout)


@unittest.skipUnless(sandbox_host.host().state == sandbox_host.BOXED, "this host starts no sandbox")
class NetworkTest(TreeCase):
    """The session reaches the hosts of its box through the filter, and nothing else of the network or the host."""

    def python(self, code, *args, far=None, **over):
        """-> what CODE prints inside, as words. FAR: the far side of an allowed host."""
        with agent_sandbox.entered(self.box(**over), (far or Far()).dial) as start:
            argv = [*start.words, sys.executable, "-I", "-c", code, *args]
            env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home)}
            done = subprocess.run(argv, pass_fds=start.fds, env=env, capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.split()

    def test_the_allowed_host_is_reached_through_the_filter(self):
        far, data = Far(), hello(ALLOWED)
        self.assertEqual(self.python(CLIENT, f"{ALLOWED}:443", data.hex(), far=far, hosts=(ALLOWED,)), ["200", data.hex()])
        self.assertEqual(far.asked, [(ALLOWED, 443)])

    def test_another_host_is_refused_by_the_filter_and_has_no_route(self):
        far = Far()
        self.assertEqual(self.python(CLIENT, "other.test:443", "", far=far, hosts=(ALLOWED,)), ["403"])
        self.assertEqual(far.asked, [])
        code = "import errno, socket\nfor a in ('192.0.2.1', '10.0.0.1', '192.168.1.1'):\n  with socket.socket() as s: print(errno.errorcode[s.connect_ex((a, 443))])"
        self.assertEqual(self.python(code, hosts=(ALLOWED,)), ["ENETUNREACH"] * 3)

    def test_a_listener_on_the_loopback_address_of_the_host_is_not_reached(self):
        code = "import errno, socket, sys\nwith socket.socket() as s: print(errno.errorcode[s.connect_ex(('127.0.0.1', int(sys.argv[1])))])"
        with socket.create_server(("127.0.0.1", 0)) as listener:
            port = str(listener.getsockname()[1])
            on_host = socket.create_connection(listener.getsockname(), 5)
            on_host.close()
            self.assertEqual(self.python(code, port, hosts=(ALLOWED,)), ["ECONNREFUSED"])
            self.assertEqual(self.python(CLIENT, f"127.0.0.1:{port}", "", hosts=(ALLOWED,)), ["403"])

    def test_no_name_is_looked_up_inside(self):
        code = """
import socket
for name in ("example.com", "secret.example.com"):
    try:
        print(socket.getaddrinfo(name, 443))
    except socket.gaierror:
        print("none")
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
    try:
        print(s.sendto(b"x", ("192.0.2.53", 53)))
    except OSError:
        print("none")
"""
        self.assertEqual(self.python(code, hosts=(ALLOWED,)), ["none"] * 3)

    def test_a_unix_socket_of_the_host_is_not_reached(self):
        """A read-only mount leads to the socket of a service; an abstract name belongs to the network namespace."""
        code = """
import socket, sys
for name in (sys.argv[1], "\\0" + sys.argv[2]):
    with socket.socket(socket.AF_UNIX) as s:
        print(s.connect_ex(name) != 0)
"""
        with socket.socket(socket.AF_UNIX) as named, socket.socket(socket.AF_UNIX) as abstract:
            base = Path(tracked_mkdtemp(dir=SHORT_SOCK_BASE))
            notes = base / ".notes"
            notes.mkdir()
            named.bind(str(notes / "s"))
            abstract.bind(f"\0{base}")
            for listener in (named, abstract):
                listener.listen()
            self.assertEqual(self.python(code, str(notes / "s"), str(base), read_dirs=(str(notes),)), ["True", "True"])

    def test_a_unix_socket_in_the_work_folder_or_the_worktree_is_not_reached_either(self):
        """The service behind it runs outside: a database that trusts the session would run programs for it there."""
        code = """
import socket, sys
for name in sys.argv[1:]:
    with socket.socket(socket.AF_UNIX) as s:
        print(s.connect_ex(name) != 0)
"""
        self.assertEqual(self.python(code, *self.listening(self.proj / ".work", self.scratch, self.worktree)), ["True"] * 3)

    def listening(self, *folders) -> list[str]:
        """-> a listening socket in each of FOLDERS, by path."""
        paths = []
        for folder in folders:
            listener = socket.socket(socket.AF_UNIX)
            self.addCleanup(listener.close)
            listener.bind(str(folder / "sock"))
            listener.listen()
            paths.append(str(folder / "sock"))
        return paths

    def test_a_server_inside_is_reached_on_the_loopback_address(self):
        """Tests that start their own server work, also through a client that reads the proxy variables."""
        code = """
import http.server, threading, urllib.request
server = http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
threading.Thread(target=server.serve_forever, daemon=True).start()
print(urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/").status, urllib.request.proxy_bypass("127.0.0.1"))
"""
        self.assertEqual(self.python(code)[0], "200")


class UnpopulatedMountTest(TreeCase):
    """entered() mounts the unpopulated submodule folder of the worktree read-only, and leaves a populated one writable."""

    def setUp(self):
        super().setUp()
        git(self.worktree, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},unpopulated")
        git(self.worktree, "update-index", "--add", "--cacheinfo", f"160000,{'2' * 40},populated")
        (self.worktree / "unpopulated").mkdir()
        (self.worktree / "populated").mkdir()
        (self.worktree / "populated" / ".git").write_text("gitdir: ../.git/modules/populated\n")

    def test_an_unpopulated_submodule_folder_is_mounted_read_only_in_the_session(self):
        kinds = self.mounted()
        self.assertEqual(kinds.get(str(self.worktree / "unpopulated")), "--ro-bind")

    def test_a_populated_submodule_folder_is_not_mounted_read_only_by_this_rule(self):
        kinds = self.mounted()
        self.assertNotEqual(kinds.get(str(self.worktree / "populated")), "--ro-bind")


class UnpopulatedSubmoduleTest(unittest.TestCase):
    """A submodule folder with no `.git` of its own is read-only for a session, so the session cannot plant one there; a populated one stays writable."""

    def setUp(self):
        self.tree = Path(os.path.realpath(tracked_mkdtemp()))
        subprocess.run(["git", "init", "-q", str(self.tree)], check=True, capture_output=True)
        for name in ("populated", "unpopulated"):
            subprocess.run(["git", "-C", str(self.tree), "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},{name}"], check=True, capture_output=True)
        (self.tree / "populated").mkdir()
        (self.tree / "populated" / ".git").write_text("gitdir: ../.git/modules/populated\n")

    def test_an_unpopulated_submodule_folder_is_read_only_for_the_session(self):
        self.assertEqual(agent_sandbox._unpopulated(str(self.tree)), [str(self.tree / "unpopulated")])

    def test_a_populated_submodule_folder_stays_writable(self):
        self.assertNotIn(str(self.tree / "populated"), agent_sandbox._unpopulated(str(self.tree)))


if __name__ == "__main__":
    unittest.main()
