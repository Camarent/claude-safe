"""The six Vibe refusals of the scan-model-fix run, replayed through vibe_guard.check on a fake worktree.

Rows a, c (a grep inside the worktree after a `| head; echo` line), b and e (reads of the project work dir, allowed when the run names it as read=) are allowed. Rows d and f reach outside the worktree and stay refused, with the allowed form named. The same replay on a bare git repo gives the same verdicts.
"""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import vibe_guard as vg
from pipeline.configuration import WORK_DIR
from pipeline.vibe_deny import FIND_SHAPE_EXAMPLE, recursive_deny
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

ALLOWED_WITH_READ = ("a", "b", "c", "e")
REFUSED_ALWAYS = ("d", "f")


class _Fixture:
    """A worktree, the project work dir (WORK_DIR) with a stage folder, and a main checkout outside the worktree, under one temp ROOT."""

    def __init__(self, root, git_repo=False):
        self.wt = os.path.join(root, "wt")
        self.work = os.path.join(root, WORK_DIR)
        self.stage = os.path.join(self.work, "scan-model-fix")
        self.main = os.path.join(root, "main")
        self.scratch = os.path.join(root, "scratch")
        for d in (os.path.join(self.wt, "core"), os.path.join(self.wt, "tests", "core"), os.path.join(self.stage, "notes"), self.main, self.scratch):
            os.makedirs(d)
        for f in (
            os.path.join(self.wt, "core", "store.py"),
            os.path.join(self.wt, "tests", "core", "test_hook.py"),
            os.path.join(self.wt, "README.md"),
            os.path.join(self.stage, "plan.toml"),
            os.path.join(self.stage, "notes", "one.md"),
            os.path.join(self.main, "README.md"),
            os.path.join(self.main, "SOURCES.md"),
        ):
            open(f, "w", encoding="utf-8").close()
        if git_repo:
            git(self.wt, "init", "-q")

    def rows(self) -> dict:
        """-> the six replay command lines, keyed a to f, with the fixture paths."""
        wt, stage, main = self.wt, self.stage, self.main
        return {
            "a": f"sed -n 1,5p {wt}/core/store.py; echo ====; grep -n needle {wt}/core/store.py '2>/dev/null' | head; echo ====; grep -rnl 'model_attempts\\|poll_interval' {wt} --include=*.toml --include=*.yaml --include=*.json '2>/dev/null' | head",
            "b": f"find {stage} -maxdepth 2 -name '*.toml' '2>/dev/null' | head",
            "c": f"grep -rln 'alpha\\|beta' {wt}/tests/ | head; echo ===; grep -rn 'alpha\\|\"engine\"' {wt}/tests/core/test_hook.py '2>/dev/null' | head",
            "d": f"find {main} -maxdepth 3 -iname '*model-host*' -o -maxdepth 3 -iname '*bench*' 2>/dev/null | grep -v node_modules | head -20",
            "e": f"grep -rln model-host {stage}/notes/ 2>/dev/null | head; grep -rn kata-m {stage}/notes/*.md 2>/dev/null | head -20",
            "f": f"grep -rn kata-m {main}/README.md {main}/SOURCES.md 2>/dev/null | head",
        }


def _verdict(fx, cmd, read=True) -> str:
    """-> the guard verdict for the bash command CMD: '' when allowed; read=the project work dir when READ, else none named."""
    return vg.check({"tool_name": "file_system.bash", "tool_input": {"command": cmd}}, fx.wt, fx.scratch, read=fx.work if read else "")


def _allowed_rows(fx, read=True) -> set:
    """-> the keys of the replay rows of FX that the guard allows."""
    return {key for key, cmd in fx.rows().items() if _verdict(fx, cmd, read) == ""}


class KataReplayTest(unittest.TestCase):
    """Each replay row gets the verdict its refusal implies: the wrongly refused rows allowed, the outside rows refused with the allowed form."""

    def setUp(self):
        self.fx = _Fixture(tracked_mkdtemp(prefix="replay-"))

    def test_rows_in_worktree_and_named_work_dir_are_allowed(self):
        self.assertEqual(_allowed_rows(self.fx), set(ALLOWED_WITH_READ))

    def test_work_dir_rows_stay_refused_when_no_read_dir_is_named(self):
        allowed = _allowed_rows(self.fx, read=False)
        self.assertEqual(allowed, {"a", "c"})
        for key in ("b", "e"):
            self.assertIn("is refused", _verdict(self.fx, self.fx.rows()[key], read=False), key)

    def test_outside_find_with_or_and_maxdepth_names_the_find_shape(self):
        why = _verdict(self.fx, self.fx.rows()["d"])
        self.assertIn("is refused", why)
        self.assertIn(FIND_SHAPE_EXAMPLE.format(worktree=self.fx.wt), why)

    def test_outside_grep_names_the_worktree_file_example(self):
        why = _verdict(self.fx, self.fx.rows()["f"])
        self.assertIn("is refused", why)
        self.assertIn(f"`grep -n needle {self.fx.wt}/README.md`", why)

    def test_refused_rows_keep_refusing_with_read_dir(self):
        for key in REFUSED_ALWAYS:
            self.assertIn("is refused", _verdict(self.fx, self.fx.rows()[key]), key)

    def test_quoted_redirect_word_gives_the_unquoted_verdict(self):
        wt, stage, main = self.fx.wt, self.fx.stage, self.fx.main
        for cmd in (
            f"find {stage} -maxdepth 2 -name '*.toml' 2>/dev/null",
            f"grep -rn needle {wt}/core 2>/dev/null",
            f"find {main} -maxdepth 2 -name '*.md' 2>/dev/null",
            f"grep -rn needle {main} 2>/dev/null",
        ):
            quoted = cmd.replace(" 2>/dev/null", " '2>/dev/null'")
            self.assertEqual(_verdict(self.fx, cmd), _verdict(self.fx, quoted), cmd)

    def test_redirect_before_find_global_option_still_refuses(self):
        """`find 2>/dev/null -P PATH` refuses as `find -P PATH` does: the redirect word must not hide the leading global option."""
        wt = self.fx.wt
        for cmd in (f"find -P {wt} -name x", f"find 2>/dev/null -P {wt} -name x"):
            self.assertIn("is refused", _verdict(self.fx, cmd), cmd)

    def test_bare_redirect_target_is_dropped_before_find_path(self):
        """`find > /dev/null STAGE -name x` reads STAGE only: the bare `>` drops its target word, so the find is allowed with the work dir named."""
        stage = self.fx.stage
        self.assertEqual(_verdict(self.fx, f"find > /dev/null {stage} -name x"), "")

    def test_recursive_deny_find_shape_example_names_or_and_maxdepth(self):
        text = recursive_deny("find", self.fx.wt, "find x -maxdepth 2 -o -name y", ("find", "x", "-maxdepth", "2", "-o", "-name", "y"))
        self.assertIn(FIND_SHAPE_EXAMPLE.format(worktree=self.fx.wt), text)


class BareRepoReplayTest(unittest.TestCase):
    """The same replay on a bare git repo with no claude-safe files gives the same verdicts."""

    def test_bare_repo_gives_the_same_verdicts(self):
        fx = _Fixture(tracked_mkdtemp(prefix="replay-bare-"), git_repo=True)
        self.assertEqual(_allowed_rows(fx), set(ALLOWED_WITH_READ))
        self.assertEqual(_allowed_rows(fx, read=False), {"a", "c"})


class BracketLeakRefusalTest(unittest.TestCase):
    """A `[[` in argument position opens no test body, so the command after it is judged: a push hidden by it is refused."""

    def setUp(self):
        self.fx = _Fixture(tracked_mkdtemp(prefix="bracket-leak-"))

    def test_comment_form_does_not_hide_git_push(self):
        self.assertNotEqual(_verdict(self.fx, "echo [[ # '\ngit push origin master"), "")

    def test_one_line_substitution_form_does_not_hide_git_push(self):
        self.assertNotEqual(_verdict(self.fx, 'echo "$(echo [[ )" ; git push origin master ; echo ""'), "")

    def test_time_keyword_form_does_not_hide_git_push(self):
        self.assertNotEqual(_verdict(self.fx, "time [[ x # y ]] ; git push origin master"), "")

    def test_open_bracket_body_does_not_hide_next_line_push(self):
        self.assertNotEqual(_verdict(self.fx, "[[ x # '\ngit push origin master # '"), "")

    def test_open_bracket_after_and_does_not_hide_next_line_push(self):
        self.assertNotEqual(_verdict(self.fx, "true && [[ x #\ngit push origin master #"), "")


if __name__ == "__main__":
    unittest.main()
