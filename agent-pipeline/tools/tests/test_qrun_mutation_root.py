import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from pipeline.configuration import ENV_GATE_KIND, ENV_QRUN_NO_RECORD, GATE_KIND_MUTATION
from tests.support.tmpdirs import tracked_mkdtemp

TOOLS = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
QRUN = os.path.join(TOOLS, "qrun.py")
NO_CHANGE_PHRASE = "no uncommitted change"  # part of the warning text: qrun prints it when a mutation gate ran on a clean tree
WRAPPER = '#!/bin/sh\nexec python3 "$(dirname "$0")/test_value.py"\n'  # a wrapper that runs the unittest file beside it
TEST_VALUE = (
    "import unittest\n"
    "from value import VALUE\n"
    "\n"
    "\n"
    "class TestValue(unittest.TestCase):\n"
    "    def test_value_is_one(self):\n"
    "        self.assertEqual(VALUE, 1)\n"
    "\n"
    "\n"
    "if __name__ == '__main__':\n"
    "    unittest.main()\n"
)
GIT_ID = ("-c", "user.name=qrun-test", "-c", "user.email=qrun-test@example.invalid", "-c", "commit.gpgsign=false")


def write_project(folder, value=1):
    """A wrapper, its unittest file and a value module that the test asserts on: the three files of one synthetic checkout."""
    os.makedirs(folder, exist_ok=True)
    for name, text in (("run.sh", WRAPPER), ("test_value.py", TEST_VALUE), ("value.py", f"VALUE = {value}\n")):
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    os.chmod(os.path.join(folder, "run.sh"), 0o755)


def git(folder, *args):
    subprocess.run(["git", "-C", folder, *GIT_ID, *args], check=True, capture_output=True)


def make_checkout(folder, value=1):
    """A git checkout of write_project with one commit and no uncommitted change."""
    write_project(folder, value)
    git(folder, "init", "-q")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "base")
    return folder


def run_qrun(cwd, cmd_word, mutation, args=()):
    """Run qrun in CWD on the command CMD_WORD ARGS, with the mutation gate kind set when MUTATION is true; -> (rc, stdout)."""
    root = tracked_mkdtemp()
    env = {k: v for k, v in os.environ.items() if k != ENV_GATE_KIND}
    env[ENV_QRUN_NO_RECORD] = "1"
    if mutation:
        env[ENV_GATE_KIND] = GATE_KIND_MUTATION
    done = subprocess.run(
        [sys.executable, QRUN, "--log", os.path.join(root, "q.log"), "--", cmd_word, *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout


class TestMutationNoMutantWarning(unittest.TestCase):
    def setUp(self):
        root = os.path.realpath(tracked_mkdtemp())
        self.a = make_checkout(os.path.join(root, "a"))
        self.b = make_checkout(os.path.join(root, "b"))
        write_project(self.b, value=2)  # the red mutant: uncommitted, in checkout B only

    def test_clean_green_mutation_run_warns_on_first_line(self):
        rc_b, out_b = run_qrun(self.b, "./run.sh", mutation=True)
        self.assertNotEqual(rc_b, 0, "the mutant in B must be red")
        self.assertNotIn(NO_CHANGE_PHRASE, out_b)
        rc_a, out_a = run_qrun(self.a, "./run.sh", mutation=True)
        self.assertEqual(rc_a, 0, "a clean baseline run stays green")
        first = out_a.splitlines()[0]
        self.assertIn(self.a, first)
        self.assertIn(NO_CHANGE_PHRASE, first)

    def test_untracked_interpreter_link_of_clean_checkout_does_not_warn(self):
        link = os.path.join(self.a, "pylink")
        os.symlink(sys.executable, link)
        with open(os.path.join(self.a, ".git", "info", "exclude"), "a", encoding="utf-8") as fh:
            fh.write("pylink\n")  # git-ignored: A stays a clean tree
        check = "import sys, value; sys.exit(0 if value.VALUE == 2 else 1)"  # VALUE 2 only in the mutant of B
        rc, out = run_qrun(self.b, link, mutation=True, args=("-c", check))
        self.assertEqual(rc, 0, "the link from B must import the mutant of B")
        self.assertNotIn(NO_CHANGE_PHRASE, out)

    def test_decoys_print_no_warning(self):
        plain = os.path.join(os.path.realpath(tracked_mkdtemp()), "plain")
        write_project(plain)
        dirty = make_checkout(os.path.join(os.path.realpath(tracked_mkdtemp()), "dirty"))
        with open(os.path.join(dirty, "extra.txt"), "w", encoding="utf-8") as fh:
            fh.write("green, uncommitted\n")
        cases = {
            "dirty_tree": (dirty, "./run.sh", True),
            "no_gate_kind": (self.a, "./run.sh", False),
            "red_run": (self.b, "./run.sh", True),
            "not_a_work_tree": (plain, "./run.sh", True),
            "absolute_wrapper_of_dirty_checkout": (self.a, os.path.join(dirty, "run.sh"), True),
        }
        for name, (cwd, cmd_word, mutation) in cases.items():
            with self.subTest(name):
                _, out = run_qrun(cwd, cmd_word, mutation)
                self.assertNotIn(NO_CHANGE_PHRASE, out)


if __name__ == "__main__":
    unittest.main()
