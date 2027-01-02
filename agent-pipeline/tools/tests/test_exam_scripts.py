"""The proof scripts of an examiner (exam_scripts): the one folder it may write, what a run of a script says, and the FIXES report that needs them."""

import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cs_report
import review_guard
from pipeline import agent_sandbox, cleanup, exam_blocks, exam_rerun, exam_scripts, examiner, report_guard, sandbox_host, session
from pipeline.configuration import ENV_AGENT_KIND, ENV_REPORT_FILE, ENV_REPORT_STEP, report_input_path
from pipeline.configuration.entry_flow import RERUN_DIFFERS, RERUN_FIXED, RERUN_NOT_RUN, RERUN_THERE
from pipeline.configuration.exam_batches import EXAM_LOOKS_KEY
from pipeline.configuration.sandbox import SANDBOX_IGNORED_MAX
from pipeline.configuration.verdicts import REPORT_ONLY_AGENTS
from tests.support.entry_stage import FAULT, L7, RAN, THERE, sha_of
from tests.support.tmpdirs import tracked_mkdtemp

STEP = "audit-exam-L7"
UNBOXED_HOST = sandbox_host.Host(sandbox_host.UNBOXED, "no bwrap")
HOSTS = list(dict.fromkeys([sandbox_host.host(), UNBOXED_HOST]))  # how scripts run here, and how they run on a host without a sandbox
OPEN_HOST = sandbox_host.Host(sandbox_host.OPEN_NETWORK, "no netns")


def on(host):
    """A context in which the host gives a script what HOST says."""
    return mock.patch.object(exam_scripts, "host", return_value=host)


def running(word):
    """-> the processes of this machine with WORD in their command line."""
    found = []
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        with contextlib.suppress(OSError):
            if word.encode() in path.read_bytes():
                found.append(path.parent.name)
    return found


class ScriptStage(unittest.TestCase):
    """A project that is its own repo, with the fault in it: the file `broken`."""

    def setUp(self):
        self.d = Path(tracked_mkdtemp()).resolve()
        self.stage = self.d / ".work" / "s"
        for name in ("reports", "feedback", "exam/L7"):
            (self.stage / name).mkdir(parents=True)
        (self.stage / "feedback" / "entries.md").write_text(L7 + "\n", encoding="utf-8")
        (self.d / "broken").touch()
        self.report = self.stage / "reports" / "report-a1.md"  # of the session; the report on an entry is a block of it
        self.block = Path(exam_blocks.block_path(str(self.stage), "a1", STEP))
        self.script = self.stage / "exam" / "L7" / "E1.sh"

    def dispatched(self, *looks):
        """The stage log says the session of the report holds LOOKS."""
        event = {"ev": "dispatch", "id": "a1", "task": "exam-s1", EXAM_LOOKS_KEY: {look: [] for look in looks if look}}
        (self.stage / "orch.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")

    def shown(self, text):
        self.script.write_text(text, encoding="utf-8")
        return exam_scripts.run(str(self.script), str(self.d), str(self.stage))


class RunTest(ScriptStage):
    def test_it_runs_in_the_repo_and_says_there_or_fixed(self):
        self.assertEqual(self.shown(THERE), exam_scripts.Shown(RERUN_THERE, "FAULT: 3 rows in, 1 out"))
        (self.d / "broken").unlink()
        self.assertEqual(self.shown(THERE), exam_scripts.Shown(RERUN_FIXED, "GONE: 3 rows out"))

    def test_any_language_with_a_shebang(self):
        self.assertEqual(self.shown(f"#!{sys.executable} -I\nprint('FAULT: x')\nraise SystemExit(1)\n").state, RERUN_THERE)

    def test_a_crash_a_bare_exit_code_and_no_shebang_prove_nothing(self):
        for text in (
            f"#!{sys.executable}\nimport moved_away\n",
            "#!/bin/sh\nexit 1\n",
            "#!/bin/sh\nexit 0\n",
            "#!/bin/sh\necho 'FAULT: x'\nexit 2\n",
            "#!/bin/sh\necho 'FAULT: x'\n",
            "echo 'FAULT: x'\nexit 1\n",
            "#!/no/such/program\n",
        ):
            with self.subTest(text):
                self.assertEqual(self.shown(text).state, RERUN_NOT_RUN)

    def test_a_script_that_hangs_is_stopped(self):
        with mock.patch.object(exam_scripts, "GATE_TIMEOUT_S", 1):
            self.assertIn("timed out", self.shown("#!/bin/sh\nsleep 30\n").said)

    def test_it_gets_four_variables_and_a_temp_folder_that_goes_away(self):
        with on(UNBOXED_HOST), mock.patch.dict(os.environ, {"GH_TOKEN": "planted", "PIPELINE_REPORT_FILE": "planted", "MY_KEY": "planted", "LANG": "C"}):
            said = self.shown(f"#!{sys.executable} -I\nimport os\nprint('FAULT:', *sorted(os.environ), os.environ['TMPDIR'])\nraise SystemExit(1)\n").said
        names, tmp = said.split()[1:-1], Path(said.split()[-1])
        self.assertLessEqual(set(names), {"HOME", "LANG", "PATH", "TMPDIR", "LC_CTYPE"})  # Python itself may add LC_CTYPE
        self.assertIn("TMPDIR", names)
        self.assertEqual(tmp.parent.parent, self.stage / "tmp")
        self.assertFalse(tmp.parent.exists())

    def test_nothing_it_started_runs_on(self):
        starts = ("{} &", "setsid {} &", "env -i setsid {} &")
        for host, start in [(h, s) for h in HOSTS for s in starts if h != UNBOXED_HOST or "env" not in s]:  # LIMIT: without a sandbox the last one escapes
            with self.subTest((host.state, start)), on(host):
                mark = f"300.{os.getpid()}{time.monotonic_ns()}"  # a sleep of this test alone
                began = time.monotonic()
                said = self.shown(f"#!/bin/sh\n{start.format('/usr/bin/sleep ' + mark)}\necho 'FAULT: x'\nexit 1\n")
                self.assertEqual(said.state, RERUN_THERE, said)
                self.assertLess(time.monotonic() - began, 60)
                for _ in range(50):
                    if not (left := running(mark)):
                        break
                    time.sleep(0.1)
                self.assertEqual(left, [])

    def test_a_flood_of_output_keeps_only_its_end(self):
        flood = f"#!{sys.executable} -I\nimport sys\nfor _ in range(300): sys.stdout.write('x' * 99999 + chr(10))\nprint('FAULT: last')\nraise SystemExit(1)\n"
        with mock.patch.object(exam_scripts, "_keep_tail", wraps=exam_scripts._keep_tail) as reader:
            self.assertEqual(self.shown(flood), exam_scripts.Shown(RERUN_THERE, "FAULT: last"))
        self.assertLessEqual(len(reader.call_args[0][1]), exam_scripts.EXAM_SCRIPT_OUTPUT_MAX)

    def test_it_runs_with_its_helper_folder_and_nothing_else_of_the_scripts_folder(self):
        for name in ("E1/rows.txt", "E2/rows.txt", "beside.txt"):
            (self.script.parent / name).parent.mkdir(exist_ok=True)
            (self.script.parent / name).write_text("7", encoding="utf-8")
        text = """#!/bin/sh
cd "$(dirname "$0")"
echo "FAULT:" *
exit $(test "$(cat E1/rows.txt)" = 7 && echo 1)
"""
        for host in HOSTS:
            with self.subTest(host.state), on(host):
                self.assertEqual(self.shown(text).said, "FAULT: E1 E1.sh")

    def test_a_shebang_that_names_a_path_outside_the_repo_or_no_program_does_not_run(self):
        outside = tracked_mkdtemp()
        for head, why in (
            (f"/bin/sh {outside}", f"a path outside the repo: {outside}"),
            (f"/usr/bin/env -S sh --x={outside}/a", f"a path outside the repo: {outside}/a"),
            (f"/bin/sh {self.d}/../x", "a path outside the repo"),
            (outside, "which is no program"),
        ):
            for host in HOSTS:
                with self.subTest((head, host.state)), on(host):
                    found = self.shown(f"#!{head}\necho 'FAULT: x'\nexit 1\n")
                    self.assertEqual(found.state, RERUN_NOT_RUN)
                    self.assertIn(why, found.said)

    def test_no_time_left_is_no_run(self):
        self.script.write_text(THERE, encoding="utf-8")
        found = exam_scripts.run(str(self.script), str(self.d), str(self.stage), time.monotonic() - 1)
        self.assertEqual(found.state, RERUN_NOT_RUN)


@unittest.skipUnless(sandbox_host.host().state == sandbox_host.BOXED, "this host starts no sandbox")
class SandboxTest(ScriptStage):
    """Real scripts in the real sandbox. Each attempt succeeds without it, so a pass here is the sandbox's work."""

    def setUp(self):
        super().setUp()
        self.home = Path(tracked_mkdtemp()).resolve()
        (self.home / ".ssh").mkdir()
        (self.home / ".ssh" / "id").write_text("private", encoding="utf-8")
        home = mock.patch.dict(os.environ, {"HOME": str(self.home), "MY_KEY": "planted"})
        home.start()
        self.addCleanup(home.stop)
        for args in (("init", "-q"), ("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "first")):
            subprocess.run(["git", "-C", str(self.d), *args], check=True)
        (self.d / ".gitignore").write_text(".work/\ncache/\n", encoding="utf-8")
        (self.d / "cache").mkdir()
        (self.d / "cache" / "old").write_text("old", encoding="utf-8")

    def python(self, body):
        """-> what a script prints that runs BODY, which sets `out`; an OSError in it is its class name."""
        lines = "\n    ".join(body.splitlines())
        return self.shown(
            f"#!{sys.executable} -I\nimport os, pathlib, socket, subprocess, sys\ntry:\n    {lines}\n"
            "except OSError as err:\n    out = type(err).__name__ + ' ' + os.strerror(err.errno)\nprint('FAULT:', out)\nraise SystemExit(1)\n"
        ).said

    def test_what_it_must_not_do_fails_inside_and_works_outside(self):
        with socket.create_server(("127.0.0.1", 0)) as server, socket.socket(socket.AF_UNIX) as service:
            service.bind(str(self.d / "sock"))  # a service of the host with its socket in the repo: a read-only mount leads to it
            service.listen()
            port = server.getsockname()[1]
            for name, body, outside in (
                ("home", "out = pathlib.Path('~/.ssh/id').expanduser().read_text()", "private"),
                ("network", f"out = socket.create_connection(('127.0.0.1', {port}), 5) and 'connected'", "connected"),
                ("unix socket", "with socket.socket(socket.AF_UNIX) as s: s.connect('sock')\nout = 'connected'", "connected"),
                ("checkout", "pathlib.Path('broken').write_text('x')\nout = 'written'", "written"),
                ("new file", "pathlib.Path('planted').write_text('x')\nout = 'written'", "written"),
                ("git folder", "pathlib.Path('.git/planted').write_text('x')\nout = 'written'", "written"),
                ("its stage", f"pathlib.Path({str(self.script)!r}).write_text('x')\nout = 'written'", "written"),
                ("processes", f"out = b'planted' in pathlib.Path('/proc/{os.getpid()}/environ').read_bytes() or 'seen'", "seen"),
            ):
                with self.subTest(name):
                    said = self.python(body)
                    self.assertRegex(said, "FAULT: (FileNotFoundError|ConnectionRefusedError|OSError Read-only|PermissionError)")
                    with on(UNBOXED_HOST):
                        self.assertEqual(self.python(body), f"FAULT: {outside}")

    def test_a_path_in_the_shebang_is_not_shown_even_when_the_line_is_let_through(self):
        """Every absolute word of the command was mounted: the home folder as an argument gave the whole home."""
        for path in (self.home, self.home / ".ssh"):
            code = f"print('FAULT:', open('{self.home}/.ssh/id').read()); raise SystemExit(1)"
            text = f'#!/usr/bin/env python3 -I -c "{code}" {path}\n'
            with self.subTest(path), mock.patch.object(exam_scripts, "_foreign", return_value=[]):
                found = self.shown(text)
                self.assertEqual(found.state, RERUN_NOT_RUN)
                self.assertIn("No such file or directory", found.said)
                with on(UNBOXED_HOST):
                    self.assertEqual(self.shown(text).said, "FAULT: private")

    def test_a_host_that_cannot_close_the_network_still_hides_the_files(self):
        with socket.create_server(("127.0.0.1", 0)) as server, on(OPEN_HOST):
            port = server.getsockname()[1]
            self.assertEqual(self.python(f"out = socket.create_connection(('127.0.0.1', {port}), 5) and 'connected'"), "FAULT: connected")
            self.assertIn("FileNotFoundError", self.python("out = pathlib.Path('~/.ssh/id').expanduser().read_text()"))
            self.assertIn("Read-only", self.python("pathlib.Path('planted').write_text('x')\nout = 'written'"))

    def test_the_ignored_folders_are_the_nearest_ones_and_no_link(self):
        for n in range(SANDBOX_IGNORED_MAX - 1):
            (self.d / "deep" / f"cache{n}").mkdir(parents=True)
        (self.d / "cache-link").symlink_to(self.home)
        (self.d / ".gitignore").write_text(".work/\ncache*\n", encoding="utf-8")
        for folder in ("a/b/cache", ".work/cache"):
            (self.d / folder).mkdir(parents=True)
        for folder in ("deep", "a/b"):  # git names the parent when all in it is ignored
            (self.d / folder / "kept").touch()
        for path in self.d.glob("**/cache*"):
            if path.is_dir() and not path.is_symlink():
                (path / "x").touch()
        found = agent_sandbox._ignored_folders(str(self.d))
        self.assertEqual((len(found), found[0]), (SANDBOX_IGNORED_MAX, str(self.d / "cache")))
        self.assertFalse([p for p in found if "link" in p or ".work" in p or "a/b" in p], found)

    def test_it_makes_its_input_in_its_temp_folder_runs_the_code_and_reads_git(self):
        places = {path.parts[2] for path in (self.d, self.home) if path.parts[1] == "tmp"}  # a repo below /tmp is mounted there
        said = self.python(
            "where = pathlib.Path(os.environ['TMPDIR'])\nempty = {p.name for p in where.iterdir()} <= PLACES\n(where / 'a.py').write_text('print(7)')\n"
            "ran = subprocess.run([sys.executable, str(where / 'a.py')], capture_output=True, text=True).stdout.strip()\n"
            "log = subprocess.run(['git', 'log', '--format=%s'], capture_output=True, text=True).stdout.strip()\n"
            "out = where, empty, ran, log, os.path.exists('broken'), sorted(k for k in os.environ if 'KEY' in k)".replace("PLACES", repr(places | {""}))
        )
        self.assertEqual(said, "FAULT: (PosixPath('/tmp'), True, '7', 'first', True, [])")
        self.assertEqual(list((self.stage / "tmp").iterdir()), [])

    def test_a_copy_of_the_repo_in_the_temp_folder_can_be_changed(self):
        text = '#!/bin/sh\nset -e\ngit archive HEAD | tar -x -C "$TMPDIR"\ncd "$TMPDIR"\ntouch new\necho \'FAULT: copied\'\nexit 1\n'
        self.assertEqual(self.shown(text).said, "FAULT: copied")

    def test_a_write_into_an_ignored_folder_works_and_is_dropped(self):
        """`scripts/dev.sh test` of this repo keeps the cache of its package manager in such a folder: read-only, no test ran."""
        said = self.python("pathlib.Path('cache/new').write_text('x')\npathlib.Path('cache/old').write_text('x')\nout = sorted(os.listdir('cache'))")
        self.assertEqual(said, "FAULT: ['new', 'old']")
        self.assertEqual([p.read_text(encoding="utf-8") for p in (self.d / "cache").iterdir()], ["old"])
        self.assertIn("Read-only", self.python("pathlib.Path('.work/x').write_text('x')\nout = 'written'"))


class SandboxNoteTest(ScriptStage):
    def test_the_rerun_says_once_how_the_scripts_ran(self):
        shown = {STEP: {"E1": exam_scripts.Shown(RERUN_FIXED, "GONE: x"), "E2": exam_scripts.Shown(RERUN_FIXED, "GONE: y")}}
        for host, found, note in (
            (UNBOXED_HOST, shown, "ran without a sandbox"),
            (OPEN_HOST, shown, "with the network of the user open"),
            (sandbox_host.Host(sandbox_host.BOXED), shown, ""),
            (UNBOXED_HOST, {STEP: {}}, ""),
        ):
            out = io.StringIO()
            with self.subTest((host.state, len(found[STEP]))), on(host), mock.patch.object(exam_rerun.exam_again, "rerun", return_value=found):
                with contextlib.redirect_stdout(out):
                    exam_rerun.main(["rerun", "--dir", str(self.d), "--stage", "s", STEP])
                self.assertIn(note, out.getvalue())
                self.assertEqual(out.getvalue().count("The proof scripts ran"), int(bool(note)))


class FindScriptTest(ScriptStage):
    def found(self, finding="E1"):
        return exam_scripts.script_of(str(self.stage), "L7", finding)

    def test_the_name_without_its_extension_is_the_id(self):
        self.script.touch()
        self.script.with_name("E1.1.sh").touch()
        (self.script.parent / "E1").mkdir()
        (self.script.parent / "E1" / "E1.json").touch()
        self.assertEqual(self.found(), (str(self.script), ""))
        self.assertEqual(self.found("E1.1"), (str(self.script.with_name("E1.1.sh")), ""))
        self.assertIn("E2 needs one script", self.found("E2")[1])

    def test_two_files_are_named_with_what_to_do(self):
        self.script.touch()
        self.script.with_suffix(".json").touch()
        path, why = self.found()
        self.assertEqual(path, "")
        self.assertIn("E1 has 2 files", why)
        self.assertIn(f"E1.json, E1.sh. Keep the one script that shows the fault; move each helper into {self.script.parent}/E1/", why)

    def test_a_linked_script_or_folder_is_refused(self):
        real = self.d / "elsewhere"
        real.mkdir()
        (real / "E1.sh").write_text(THERE, encoding="utf-8")
        self.script.symlink_to(real / "E1.sh")
        self.assertIn("is a link", self.found()[1])
        self.script.unlink()
        self.script.write_text(THERE, encoding="utf-8")
        (self.script.parent / "E1").symlink_to(real)
        self.assertIn("E1 is a link", self.found()[1])
        (self.script.parent / "E1").unlink()
        self.script.unlink()
        self.script.parent.rmdir()
        self.script.parent.symlink_to(real)
        self.assertIn("through a link", self.found()[1])


class RunAgainTest(ScriptStage):
    def again(self, text, sha=None):
        self.script.write_text(text, encoding="utf-8")
        finding = {"id": "E1", "script_sha256": sha_of(text) if sha is None else sha}
        return exam_scripts.run_again(str(self.stage), "L7", finding, str(self.d), time.monotonic() + 60)

    def test_only_the_script_that_proved_the_finding_runs(self):
        self.assertEqual(self.again(THERE).state, RERUN_THERE)
        for sha in (sha_of(THERE + "#"), ""):
            with self.subTest(sha), mock.patch.object(exam_scripts, "run") as run:
                self.assertEqual(self.again(THERE, sha).state, RERUN_NOT_RUN)
                run.assert_not_called()

    def test_a_changed_helper_file_is_a_changed_proof(self):
        rows = self.script.parent / "E1" / "data" / "rows.txt"
        new = rows.with_name("new")
        rows.parent.mkdir(parents=True)
        rows.write_text("7", encoding="utf-8")
        text = f"#!{sys.executable} -I\nimport pathlib\nprint('FAULT:', *pathlib.Path(__file__).parent.glob('E1/data/*'))\nraise SystemExit(1)\n"
        self.script.write_text(text, encoding="utf-8")
        proved = exam_scripts.script_sha(str(self.script))
        self.assertEqual(self.again(text, proved).state, RERUN_THERE)
        for change, back in (
            (lambda: rows.write_text("8", encoding="utf-8"), lambda: rows.write_text("7", encoding="utf-8")),
            (lambda: rows.rename(rows.with_name("other")), lambda: rows.with_name("other").rename(rows)),
            (new.touch, new.unlink),
            (new.mkdir, new.rmdir),
            (lambda: new.symlink_to("rows.txt"), new.unlink),
        ):
            change()
            found = self.again(text, proved)
            self.assertEqual(found.state, RERUN_NOT_RUN)
            self.assertIn("proof changed", found.said)
            back()
            self.assertEqual(self.again(text, proved).state, RERUN_THERE)

    def test_a_helper_that_leaves_files_beside_itself_changes_no_proof(self):
        """Python writes its bytecode beside a module it imports."""
        helper = self.script.parent / "E1" / "helper.py"
        helper.parent.mkdir()
        helper.write_text("seen = 'x'\n", encoding="utf-8")
        text = f"#!{sys.executable}\nimport os, sys\nsys.path.insert(0, os.path.splitext(__file__)[0])\nimport helper\nprint('FAULT:', helper.seen)\nraise SystemExit(1)\n"
        self.script.write_text(text, encoding="utf-8")
        proved = exam_scripts.script_sha(str(self.script))
        for host in HOSTS:
            with self.subTest(host.state), on(host):
                self.assertEqual([self.again(text, proved).state for _ in range(2)], [RERUN_THERE] * 2)
        self.assertEqual(list(helper.parent.iterdir()), [helper])

    def test_a_fault_that_shows_once_is_no_still_there(self):
        flaky = "#!/bin/sh\ntest -f broken && { rm broken; echo 'FAULT: x'; exit 1; }\necho 'GONE: y'\n"
        with on(UNBOXED_HOST):  # in the sandbox no script changes what the next run sees
            found = self.again(flaky)
        self.assertEqual(found.state, RERUN_DIFFERS)
        self.assertIn("still there: FAULT: x; then fixed: GONE: y", found.said)


class WriteRuleTest(ScriptStage):
    """The real refusal: twelve sessions put their check in the scratch folder, as their brief said, and the hook denied each one."""

    def denied(self, path, *agents, step=STEP):
        agents = agents or ("examiner",)
        self.dispatched(step)
        return bool(report_guard.deny_reason(str(path), str(self.d), str(self.report), *agents))

    def test_the_examiner_may_write_its_scripts_and_scratch_files_and_nothing_more(self):
        self.assertFalse(self.denied(self.script))
        self.assertFalse(self.denied(report_input_path(str(self.report))))
        self.assertFalse(self.denied(self.stage / "tmp" / "chk.py"))
        os.symlink(self.d, self.stage / "exam" / "up")
        for path in (
            self.d / "app.py",
            self.stage / "exam",
            self.stage / "exam" / ".." / "TASKS.md",
            self.stage / "exam/up/app.py",
            self.stage / "exam/L8/E1.sh",
            self.stage / "exam/E1.sh",
        ):
            with self.subTest(path):
                self.assertTrue(self.denied(path))

    def test_no_other_agent_may(self):
        for agent in REPORT_ONLY_AGENTS:
            with self.subTest(agent):
                self.assertEqual(self.denied(self.script, agent), agent != "examiner")

    def test_a_session_writes_the_scripts_of_each_entry_it_holds(self):
        self.dispatched(STEP, "audit-exam-L8")
        for entry, denied in (("L7", False), ("L8", False), ("L9", True)):
            with self.subTest(entry):
                self.assertEqual(bool(report_guard.deny_reason(str(self.stage / "exam" / entry / "E1.sh"), str(self.d), str(self.report), "examiner")), denied)

    def test_a_session_an_older_version_started_keeps_its_folder(self):
        event = {"ev": "dispatch", "id": "a1", "task": STEP, "role": "examiner"}
        (self.stage / "orch.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
        self.assertEqual(report_guard.deny_reason(str(self.script), str(self.d), str(self.report), "examiner"), "")

    def test_the_second_look_writes_there_and_a_session_without_an_entry_does_not(self):
        self.assertFalse(self.denied(self.script, step=STEP + "-2"))
        for step in ("", "audit-arch", "audit-exam-L70"):
            with self.subTest(step):
                self.assertTrue(self.denied(self.script, step=step))

    def test_an_examiner_together_with_another_agent_may_not(self):
        self.assertFalse(self.denied(self.script, "examiner", "examiner"))
        self.assertTrue(self.denied(self.script, "examiner", "arch-auditor"))

    def test_a_linked_scripts_folder_is_refused(self):
        self.script.parent.rmdir()
        (self.stage / "exam").rmdir()
        os.symlink(self.d, self.stage / "exam")
        (self.d / "L7").mkdir()
        self.assertTrue(self.denied(self.stage / "exam" / "L7" / "app.py"))

    def test_the_hook_lets_the_script_through(self):
        self.dispatched(STEP)
        for name, denied in (("exam/L7/E1.py", False), ("exam/L8/E1.py", True), ("tmp/E1.py", False), ("TASKS.md", True)):
            call = {"tool_name": "Write", "tool_input": {"file_path": str(self.stage / name), "content": "x"}, "cwd": str(self.d), "agent_type": "examiner"}
            env = {k: v for k, v in os.environ.items() if not k.startswith("PIPELINE_")} | session.report_env("examiner", str(self.report), STEP)
            done = subprocess.run(
                [sys.executable, "-I", review_guard.__file__],
                input=json.dumps(call),
                capture_output=True,
                text=True,
                timeout=60,
                env=env,
                cwd=self.d,
                check=True,
            )
            with self.subTest(name):
                self.assertEqual("deny" in done.stdout, denied, done.stdout)

    def test_cleanup_keeps_the_scripts(self):
        self.script.write_text(THERE, encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(self.d)], check=True)
        cleanup.cleanup(str(self.d), tmp_root=tracked_mkdtemp(), now=10**10)
        self.assertTrue(self.script.is_file())


class ReportTest(ScriptStage):
    def write(self, word="FIXES", status="partly met", *findings, event=None):
        self.dispatched(STEP)
        if event:
            (self.stage / "orch.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
        exam = {"status": status, "findings": list(findings), "unchecked": [], "scenarios": RAN}
        text = json.dumps({"verdict": word, "examination": exam}) + "\n# examiner, b (abcdef1)\n- cut: ran"
        Path(report_input_path(str(self.report))).write_text(text, encoding="utf-8")
        err = io.StringIO()
        env = {ENV_AGENT_KIND: "examiner", ENV_REPORT_FILE: str(self.report), ENV_REPORT_STEP: STEP}
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = cs_report.main(["write"], env, self.d)
        return code, err.getvalue()

    def test_fixes_without_a_script_is_refused_and_says_where_it_goes(self):
        code, err = self.write("FIXES", "partly met", FAULT)
        self.assertEqual(code, 1)
        self.assertIn(f"E1 needs one script `{self.stage}/exam/L7/E1.<extension>`", err)
        self.assertFalse(self.block.exists())

    def test_fixes_needs_a_script_that_shows_the_fault_now(self):
        self.script.write_text(THERE, encoding="utf-8")
        self.assertEqual(self.write("FIXES", "partly met", FAULT), (0, ""))
        (self.d / "broken").unlink()
        code, err = self.write("FIXES", "partly met", FAULT)
        self.assertEqual(code, 1)
        self.assertIn("does not show the fault of E1 now (fixed: GONE: 3 rows out)", err)

    def test_a_script_that_could_not_run_proves_nothing(self):
        for text in ("#!/bin/sh\nexit 3\n", "#!/bin/sh\nexit 1\n", "#!/no/such/program\n"):
            with self.subTest(text):
                self.script.write_text(text, encoding="utf-8")
                code, err = self.write("FIXES", "partly met", FAULT)
                self.assertEqual(code, 1)
                self.assertIn(f"now ({RERUN_NOT_RUN}:", err)
                self.assertIn('put its scenario in "unchecked" as `not checked`, with the reason', err)
                self.assertFalse(self.block.exists())

    def test_the_report_holds_the_hash_of_the_script_and_not_one_the_agent_gives(self):
        self.script.write_text(THERE, encoding="utf-8")
        self.assertEqual(self.write("FIXES", "partly met", {**FAULT, "script_sha256": "mine"}), (0, ""))
        (finding,) = examiner.blocking_findings(self.block.read_text(encoding="utf-8"))
        self.assertEqual(finding, {**FAULT, "script_sha256": sha_of(THERE)})

    def test_the_report_says_when_its_scripts_ran_unboxed(self):
        self.script.write_text(THERE, encoding="utf-8")
        for host, count in ((UNBOXED_HOST, 1), (sandbox_host.host(), int(sandbox_host.host().state != sandbox_host.BOXED))):
            with self.subTest(host.state), on(host):
                self.assertEqual(self.write("FIXES", "partly met", FAULT), (0, ""))
                text = self.block.read_text(encoding="utf-8")
                self.assertEqual(text.count("ran without a sandbox"), count)
                self.assertEqual(len(examiner.blocking_findings(text)), 1)

    def test_each_blocking_finding_needs_its_own_and_a_small_one_none(self):
        self.script.write_text(THERE, encoding="utf-8")
        code, err = self.write("FIXES", "partly met", FAULT, {**FAULT, "id": "E2"}, {**FAULT, "id": "E3", "severity": "low"})
        self.assertEqual(code, 1)
        self.assertIn("E2 needs one script", err)
        self.assertNotIn("E3", err)

    def test_a_session_that_an_older_version_started_needs_its_script_too(self):
        """Its step is the look itself and its event names no looks; the command it runs is the new one."""
        for made in (False, True):
            with self.subTest(made):
                if made:
                    self.script.write_text(THERE, encoding="utf-8")
                event = {"ev": "dispatch", "id": "a1", "task": STEP, "role": "examiner"}
                code, err = self.write("FIXES", "partly met", FAULT, event=event)
                self.assertEqual((code, self.report.exists()), (0, True) if made else (1, False), err)
                self.assertEqual("E1 needs one script" in err, not made)

    def test_clean_needs_none(self):
        self.assertEqual(self.write("CLEAN", "met", {**FAULT, "severity": "low"}), (0, ""))


if __name__ == "__main__":
    unittest.main()
