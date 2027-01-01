"""vibe_sign_in and vibe_token_writer: a session gets a short-lived token of the browser sign-in and never the refresh token, and no token leaves it.
Every token here is made up, the Vibe of the tests is a stand-in, and no test renews anything: the writer is passed in."""

import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import agent_sandbox, claude, provider_vibe, routed_session, sandbox_host, vibe_guard, vibe_log, vibe_sign_in
from pipeline import vibe_token_writer as writer_mod
from pipeline.configuration import ENV_OUTPUT_FILES, ENV_REPORT_FILE, ENV_SCRATCH_DIR, VIBE_PROVIDER
from pipeline.configuration.vibe_sign_in import SIGN_IN_ENTRY, SIGN_IN_FILE_BYTES, SIGN_IN_REDACTED, SIGN_IN_TOKENS
from tests.support.sandbox_tree import SESSION_ENV, TreeCase
from tests.support.tmpdirs import tracked_mkdtemp

ID_TOKEN = ".".join(("eyJ" + "a" * 20, "eyJ" + "b" * 30, "c" * 40))  # the form of a token, no token
REFRESH, ACCESS = ("-".join((name, "secret", "fake")) for name in ("refresh", "access"))  # joined here: a search for them never finds this file
ROUTE = {"provider": VIBE_PROVIDER, "model": "m", "max_turns": 3, "time_limit": 9}


def bundle(id_token=ID_TOKEN, life=900.0):
    """The fields Vibe 3.2 saves for a sign-in."""
    now = time.time()
    return {
        "version": 1,
        "issuer": "https://issuer.example.com",
        "client_id": "cli",
        "audience": "https://api.example.com",
        "subject": "u",
        "access_token": ACCESS,
        "refresh_token": REFRESH,
        "id_token": id_token,
        "expires_at": now + 3600,
        "nonce": None,
        "id_token_expires_at": now + life,
        "tenant": {"selection": "", "organization_id": "o", "workspace_id": "w"},
        "session_id": "s",
    }


def put_token(_cmd, place, id_token=ID_TOKEN, life=900.0):
    """Stands in for vibe_sign_in.write_token."""
    found = bundle(id_token, life)
    writer_mod.write(place, writer_mod.session_text(found, SIGN_IN_ENTRY, SIGN_IN_FILE_BYTES))
    return found["id_token_expires_at"]


def signed_in(home, mechanism="oidc"):
    """Give HOME the files of a browser sign-in."""
    vibe = Path(home, ".vibe")
    vibe.mkdir(exist_ok=True)
    (vibe / SIGN_IN_TOKENS).write_text(json.dumps({"version": 1, "entries": {SIGN_IN_ENTRY: json.dumps(bundle())}}))
    (vibe / "auth_mechanism.json").write_text(json.dumps({"version": 1, "mechanism": mechanism, "ignore_shell_api_key": True}))
    return vibe


class ChoiceTest(unittest.TestCase):
    def test_the_recorded_choice_of_vibe_decides_also_beside_a_key(self):
        home = tracked_mkdtemp()
        self.assertFalse(vibe_sign_in.uses_sign_in(home), "nothing there: the API key path, as before")
        vibe = signed_in(home)
        (vibe / ".env").write_text("MISTRAL_API_KEY=fake\n")
        self.assertTrue(vibe_sign_in.uses_sign_in(home))
        signed_in(home, mechanism="api_key")
        self.assertFalse(vibe_sign_in.uses_sign_in(home))
        for record in ("{", "[]", "{}"):
            (vibe / "auth_mechanism.json").write_text(record)
            self.assertTrue(vibe_sign_in.uses_sign_in(home), "no record: the stored sign-in comes first")
        (vibe / SIGN_IN_TOKENS).unlink()
        self.assertFalse(vibe_sign_in.uses_sign_in(home))


class WriterTest(unittest.TestCase):
    def setUp(self):
        self.place = os.path.join(tracked_mkdtemp(), "t.json")
        Path(self.place).touch(mode=0o600)
        self.request = {"place": self.place, "entry": SIGN_IN_ENTRY, "size": SIGN_IN_FILE_BYTES, "min_life_s": 300}

    def service(self, *lives):
        """-> Vibe's OidcService with a token of each life in turn; asked records the calls."""
        self.asked: list[dict] = []
        left = iter(lives)

        async def access_tokens(**how):
            self.asked.append(how)
            found = bundle(life=next(left))
            return SimpleNamespace(**found, model_dump_json=lambda: json.dumps(found))

        return lambda: SimpleNamespace(access_tokens=access_tokens)

    def test_only_the_id_token_goes_to_the_session(self):
        found = writer_mod.answer(self.request, self.service(900))
        text = Path(self.place).read_text()
        for secret in (REFRESH, ACCESS):
            self.assertNotIn(secret, text)
        kept = json.loads(json.loads(text)["entries"][SIGN_IN_ENTRY])
        self.assertEqual((kept["id_token"], kept["refresh_token"], kept["access_token"]), (ID_TOKEN, None, ""))
        self.assertEqual(kept["expires_at"], kept["id_token_expires_at"], "the life of the ID token, not the longer one of the access token")
        self.assertEqual(list(found), ["expires_at"])
        self.assertEqual(len(text), SIGN_IN_FILE_BYTES)

    def test_a_token_is_renewed_only_when_little_life_is_left(self):
        writer_mod.answer(self.request, self.service(900))
        self.assertEqual([how.get("force_refresh", False) for how in self.asked], [False])
        found = writer_mod.answer(self.request, self.service(200, 900))
        self.assertEqual([how.get("force_refresh", False) for how in self.asked], [False, True])
        self.assertGreater(found["expires_at"], time.time() + 300)

    def test_an_error_names_no_secret(self):
        class KnownError(Exception):
            pass

        def service(error):
            return mock.Mock(side_effect=error)

        self.assertEqual(writer_mod.answer(self.request, service(KnownError("re-login required")), (KnownError,)), {"error": "re-login required"})
        unknown = writer_mod.answer(self.request, service(ValueError(f"bad {REFRESH}")), (KnownError,))
        self.assertNotIn(REFRESH, unknown["error"])
        self.assertIn("ValueError", unknown["error"])

    def test_a_shorter_token_leaves_nothing_of_the_one_before_in_the_same_file(self):
        before = os.stat(self.place).st_ino
        put_token((), self.place, ID_TOKEN + "x" * 50)
        put_token((), self.place, "short")
        self.assertEqual(os.stat(self.place).st_ino, before)
        self.assertNotIn("xxx", Path(self.place).read_text())
        self.assertEqual(json.loads(json.loads(Path(self.place).read_text())["entries"][SIGN_IN_ENTRY])["id_token"], "short")

    def test_no_token_is_written_through_a_link_or_to_a_new_file(self):
        link = f"{self.place}.link"
        os.symlink(self.place, link)
        for place in (link, f"{self.place}.new"):
            with self.assertRaises(OSError):
                put_token((), place)
        self.assertEqual(os.path.getsize(self.place), 0)

    def test_a_token_too_large_for_the_file_is_an_error(self):
        with self.assertRaises(writer_mod.WriterError):
            writer_mod.session_text(bundle("x" * SIGN_IN_FILE_BYTES), SIGN_IN_ENTRY, SIGN_IN_FILE_BYTES)


class WriteTokenTest(unittest.TestCase):
    """The call of the writer program; the Python of Vibe is a stand-in."""

    def setUp(self):
        self.tmp = Path(tracked_mkdtemp())
        self.place = str(self.tmp / "t.json")

    def vibe(self, python):
        program = self.tmp / "vibe"
        program.write_text(f"#!{python}\n")
        program.chmod(0o755)
        return (str(program),)

    def fake_python(self, prints):
        python = self.tmp / "python-fake"
        python.write_text(f"#!/bin/sh\necho \"$@\" > {self.tmp}/argv\nenv > {self.tmp}/env\ncat > {self.tmp}/stdin\ncat <<'END'\n{prints}\nEND\n")
        python.chmod(0o755)
        return self.vibe(python)

    def test_the_python_of_vibe_runs_the_writer_on_the_token_file_of_vibe(self):
        cmd = self.fake_python('{"expires_at": 12.5}')
        with mock.patch.dict(os.environ, {"GH_TOKEN": "fake"}):
            self.assertEqual(vibe_sign_in.write_token(cmd, self.place), 12.5)
        self.assertEqual((self.tmp / "argv").read_text().split(), ["-I", writer_mod.__file__])
        env = (self.tmp / "env").read_text()
        self.assertIn("VIBE_TOKEN_STORE=file", env)
        self.assertNotIn("GH_TOKEN", env)
        self.assertEqual(json.loads((self.tmp / "stdin").read_text())["place"], self.place)

    def test_every_failure_of_the_writer_is_a_sign_in_error(self):
        cases = {'{"error": "re-login required"}': "re-login required", "": "no answer", "[1]": "no answer", "{}": "no answer"}
        for prints, why in cases.items():
            with self.subTest(prints), self.assertRaisesRegex(vibe_sign_in.SignInError, why):
                vibe_sign_in.write_token(self.fake_python(prints), self.place)
        for cmd in (("no-such-vibe",), self.vibe("/bin/sh"), self.vibe("/usr/bin/env python3")):
            with self.subTest(cmd), self.assertRaises(vibe_sign_in.SignInError):
                vibe_sign_in.write_token(cmd, self.place)

    def test_a_ctrl_c_lets_a_running_renewal_finish(self):
        started, go, saved = self.tmp / "started", self.tmp / "go", self.tmp / "saved"
        os.mkfifo(go)
        python = self.tmp / "python-fake"
        python.write_text(f"#!/bin/sh\ncat > /dev/null\ntouch {started}\nread -r _ < {go}\ntouch {saved}\n")
        python.chmod(0o755)
        procs: list[subprocess.Popen] = []

        class Interrupted(subprocess.Popen):
            def communicate(self, *args, **kwargs):
                procs.append(self)
                assert self.stdin is not None
                self.stdin.close()
                raise KeyboardInterrupt

        with mock.patch.object(vibe_sign_in.subprocess, "Popen", Interrupted), self.assertRaises(KeyboardInterrupt):
            vibe_sign_in.write_token(self.vibe(python), self.place)
        assert procs[0].stdout is not None
        self.addCleanup(procs[0].stdout.close)
        self.addCleanup(procs[0].wait)
        self.addCleanup(procs[0].kill)
        with open(go, "w", encoding="utf-8") as f:  # opens when the writer got that far
            f.write("go\n")
        self.assertEqual(procs[0].wait(10), 0)
        self.assertTrue(saved.exists())

    def test_a_writer_that_hangs_is_an_error(self):
        python = self.tmp / "python-fake"
        python.write_text("#!/bin/sh\nexec sleep 60\n")
        python.chmod(0o755)
        with mock.patch.object(vibe_sign_in, "SIGN_IN_WRITER_TIMEOUT_S", 0.1), self.assertRaisesRegex(vibe_sign_in.SignInError, "did not run"):
            vibe_sign_in.write_token(self.vibe(python), self.place)

    def test_a_python_without_vibe_reaches_no_sign_in(self):
        with self.assertRaisesRegex(vibe_sign_in.SignInError, "this version of Vibe"):
            vibe_sign_in.write_token(self.vibe(sys.executable), self.place)


class KeptTest(unittest.TestCase):
    def setUp(self):
        self.home, self.session = tracked_mkdtemp(), tracked_mkdtemp()
        self.place = os.path.join(self.session, SIGN_IN_TOKENS)

    def kept(self, writer):
        return vibe_sign_in.kept(("vibe",), self.home, self.session, writer=writer)

    def test_an_api_key_user_gets_no_file_and_no_call(self):
        writer = mock.Mock()
        with self.kept(writer) as token:
            self.assertIsNone(token)
        writer.assert_not_called()
        self.assertEqual(os.listdir(self.session), [])

    def test_the_token_file_is_private_and_goes_with_the_session(self):
        signed_in(self.home)
        with self.kept(put_token) as token:
            self.assertEqual(os.stat(self.place).st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(Path(self.session, "auth_mechanism.json").read_text())["mechanism"], "oidc")
            self.assertEqual(token.error(), "")
        self.assertFalse(os.path.exists(self.place))

    def test_no_valid_sign_in_is_an_error_and_leaves_no_token_file(self):
        signed_in(self.home)
        with self.assertRaises(vibe_sign_in.SignInError), self.kept(mock.Mock(side_effect=vibe_sign_in.SignInError("over"))):
            self.fail("the session must not start")
        self.assertFalse(os.path.exists(self.place))

    def test_the_token_is_renewed_while_the_session_runs_and_a_failed_try_is_made_again(self):
        signed_in(self.home)
        renewed, tries = threading.Event(), []

        def writer(cmd, place):
            tries.append(place)
            if len(tries) == 2:
                raise vibe_sign_in.SignInError("offline")
            if len(tries) == 3:
                renewed.set()
            return put_token(cmd, place, f"token-{len(tries)}", life=1 if len(tries) == 1 else 900)

        with mock.patch.object(vibe_sign_in, "SIGN_IN_RETRY_S", 0.01), self.kept(writer) as token:
            self.assertTrue(renewed.wait(10))
            deadline = time.monotonic() + 10
            while token.problem and time.monotonic() < deadline:
                os.sched_yield()
            self.assertEqual((token.problem, token.error()), ("", ""))
            self.assertIn("token-3", Path(self.place).read_text())
        self.assertEqual(len(tries), 3)

    def test_a_token_that_ended_is_an_error_and_one_that_lives_is_none(self):
        over, alive = vibe_sign_in.Token(time.time() - 1, "offline"), vibe_sign_in.Token(time.time() + 60, "offline")
        self.assertIn("offline", over.error())
        self.assertIn("run `vibe` once", over.error())
        self.assertEqual(alive.error(), "")


# the stand-in for Vibe: it shows where a token is to be found, then leaks it on every way out of a session
LEAKY_VIBE = """
import json, os, sys
args = sys.argv[1:]
home, outdir = os.environ["VIBE_HOME"], args[args.index("--output-dir") + 1]
with open(os.path.join(home, {token_file!r})) as f:
    token = json.loads(json.loads(f.read())["entries"][{entry!r}])["id_token"]
seen = {{"argv": args, "env": dict(os.environ), "out": {{n: open(os.path.join(outdir, n)).read() for n in os.listdir(outdir)}}, "home": sorted(os.listdir(home))}}
with open({log!r}, "w") as f:
    json.dump(seen, f)
if {mode!r} == "crash":
    sys.exit("Error: sign-in expired " + token)
with open(os.path.join(home, {blocked!r}), "a") as f:
    f.write(json.dumps({{"kind": "REFUSED", "command": "echo " + token, "reason": "x"}}) + "\\n")
with open(os.environ[{report_env!r}], "w") as f:
    f.write("VERDICT: DONE\\n" + token + "\\n")
with open(os.environ[{output_env!r}], "w") as f:
    f.write(token)
with open(os.path.join(outdir, "export.json"), "w") as f:
    json.dump({{"usage": {{}}, "steps": 1, "result": "ok " + token, "tool_calls": [{{"tool": "bash", "command": "echo " + token, "status": "denied", "why": token}}]}}, f)
"""


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tracked_mkdtemp())
        self.home, self.worktree, self.report = self.tmp / "home", self.tmp / "wt", self.tmp / "report-x.md"
        self.home.mkdir()
        self.worktree.mkdir()
        self.temp = self.tmp / "temp"
        self.temp.mkdir()
        temp = mock.patch.object(tempfile, "tempdir", str(self.temp))
        temp.start()
        self.addCleanup(temp.stop)
        env = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def run_vibe(self, mode="ok", writer=put_token, **options):
        program = self.tmp / "vibe.py"
        program.write_text(
            LEAKY_VIBE.format(
                token_file=SIGN_IN_TOKENS,
                entry=SIGN_IN_ENTRY,
                log=str(self.tmp / "seen"),
                mode=mode,
                blocked=vibe_log.BLOCKED_LOG,
                report_env=ENV_REPORT_FILE,
                output_env=ENV_OUTPUT_FILES,
            )
        )
        env = {ENV_SCRATCH_DIR: str(self.tmp / "scratch"), ENV_REPORT_FILE: str(self.report), ENV_OUTPUT_FILES: str(self.tmp / "output")}
        options = {"sign_in": partial(vibe_sign_in.kept, writer=writer), "sandbox": lambda _box: contextlib.nullcontext(agent_sandbox.Start([])), **options}
        return provider_vibe.run(
            ROUTE,
            "p",
            str(self.worktree),
            30,
            env,
            ("Bash",),
            shape=claude.usage,
            vibe_cmd=(sys.executable, "-I", str(program)),
            sleep=lambda _s: None,
            **options,
        )

    def test_no_token_in_the_command_line_the_environment_the_output_folder_or_what_comes_back(self):
        (signed_in(self.home) / ".env").write_text("MISTRAL_API_KEY=fake\n")
        res = self.run_vibe()
        seen = json.loads((self.tmp / "seen").read_text())
        self.assertNotIn(ID_TOKEN, json.dumps(seen))
        self.assertIn(SIGN_IN_TOKENS, seen["home"])
        self.assertNotIn(".env", seen["home"], "Vibe does not use the key beside a sign-in, so the session does not get it")
        self.assertEqual((res["clean_failure"], res["result"]), (False, f"ok {SIGN_IN_REDACTED}"))
        self.assertEqual(len(res["refused"]), 1)
        self.assertNotIn(ID_TOKEN, json.dumps(res))
        self.assertEqual(self.report.read_text(), f"VERDICT: DONE\n{SIGN_IN_REDACTED}\n")
        self.assertEqual((self.tmp / "output").read_text(), SIGN_IN_REDACTED)
        left = [p for p in self.tmp.rglob("*") if p.is_file() and ID_TOKEN in p.read_text(errors="replace")]
        self.assertEqual(left, [self.home / ".vibe" / SIGN_IN_TOKENS], "only the file of the user's own Vibe")

    def test_a_token_that_ended_during_the_session_is_a_clean_failure_of_its_own_kind(self):
        signed_in(self.home)
        res = self.run_vibe("crash", partial(put_token, life=-1))
        self.assertEqual((res["clean_failure"], res["failure_kind"]), (True, "sign_in"))
        self.assertIn("expired while the session ran", res["error"])
        self.assertNotIn(ID_TOKEN, json.dumps(res))

    def test_a_crash_with_a_valid_token_keeps_its_kind(self):
        signed_in(self.home)
        self.assertEqual(self.run_vibe("crash")["failure_kind"], "crash")

    def test_without_a_valid_sign_in_nothing_runs_and_the_role_falls_back(self):
        signed_in(self.home)
        res = self.run_vibe(writer=mock.Mock(side_effect=vibe_sign_in.SignInError("re-login required")))
        self.assertEqual((res["clean_failure"], res["failure_kind"]), (True, "sign_in"))
        self.assertIn("run `vibe` once", res["error"])
        self.assertFalse((self.tmp / "seen").exists())
        self.assertEqual(os.listdir(self.temp), [], "the private home is gone")

    def test_no_session_runs_outside_the_sandbox_beside_a_sign_in(self):
        signed_in(self.home)
        writer = mock.Mock()
        res = self.run_vibe(writer=writer, sandbox=None)
        self.assertEqual((res["clean_failure"], res["failure_kind"]), (True, "sign_in"))
        writer.assert_not_called()
        self.assertFalse((self.tmp / "seen").exists())

    def test_a_run_without_the_option_knows_only_the_key(self):
        signed_in(self.home)
        with mock.patch.object(vibe_guard, "confine", wraps=vibe_guard.confine) as confine:
            res = self.run_vibe("crash", sign_in=None)
        self.assertFalse(confine.call_args.args[5].signed_in)
        self.assertTrue(res["clean_failure"])

    def test_the_routed_session_hands_the_sign_in_on_and_has_none_of_its_own(self):
        for given in (None, vibe_sign_in.kept):
            with (
                mock.patch.object(routed_session, "_route_row", return_value=ROUTE),
                mock.patch.object(routed_session, "_sandbox_of", return_value=(None, "", True)),
                mock.patch.object(provider_vibe, "run", return_value={"provider": VIBE_PROVIDER}) as run,
            ):
                routed_session.session(["-p", "x"], str(self.worktree), 1, sign_in=given, role="dev", tier=2)
            self.assertIs(run.call_args.kwargs.get("sign_in"), given)


@unittest.skipUnless(sandbox_host.host().state == sandbox_host.BOXED, "this host starts no sandbox")
class SandboxedTest(TreeCase):
    """In a real sandbox, with the files of a made-up sign-in in the home of the test."""

    def setUp(self):
        super().setUp()
        signed_in(self.home)
        config = vibe_guard.confine(str(self.worktree), str(self.home), str(self.scratch), own=vibe_guard.OwnReport(sandboxed=True, signed_in=True))
        self.job = os.path.dirname(config)
        self.addCleanup(vibe_guard.remove_home, self.job)
        self.token = os.path.join(self.job, SIGN_IN_TOKENS)

    def inside(self, script, between=lambda: None):
        """Run SCRIPT in the sandbox; BETWEEN runs on the host once it printed its first line. -> (stdout, stderr)"""
        box = self.box(job_home=self.job, read_only=vibe_guard.read_only_files(self.job, str(self.home), signed_in=True))
        with agent_sandbox.entered(box) as start:
            env = {**SESSION_ENV, "HOME": str(self.home)}
            words = [*start.words, "bash", "-c", script]
            pipe = subprocess.PIPE
            with subprocess.Popen(words, pass_fds=start.fds, env=env, stdin=pipe, stdout=pipe, stderr=pipe, text=True) as proc:
                assert proc.stdout is not None
                first = proc.stdout.readline()
                between()
                out, err = proc.communicate("go\n", timeout=60)
        return first + out, err

    def test_the_session_reads_its_own_token_and_nothing_of_the_sign_in_of_the_user(self):
        with vibe_sign_in.kept(("vibe",), str(self.home), self.job, writer=put_token):
            out, _ = self.inside(
                f"cat {self.token}; echo; ls -A {self.home}/.vibe; cat {self.home}/.vibe/*; grep -rs -e {REFRESH} -e {ACCESS} {self.home} {self.root} /tmp /proc/1/root{self.home}"
            )
        self.assertIn(ID_TOKEN, out)
        for secret in (REFRESH, ACCESS):
            self.assertNotIn(secret, out)
        self.assertNotIn(SIGN_IN_TOKENS, out)

    def test_the_session_cannot_change_its_token_and_sees_a_renewed_one(self):
        with vibe_sign_in.kept(("vibe",), str(self.home), self.job, writer=put_token):
            script = f"echo x > {self.token}; rm -f {self.token}; mv {self.token} {self.job}/x; echo ready; read -r _; cat {self.token}"
            out, err = self.inside(script, between=lambda: put_token((), self.token, "second"))
        self.assertIn('\\"id_token\\": \\"second\\"', out)
        self.assertIn("Read-only file system", err)


if __name__ == "__main__":
    unittest.main()
