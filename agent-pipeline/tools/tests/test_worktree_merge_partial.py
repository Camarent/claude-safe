"""wt.py merge: a Conflict names the nested repos already merged in the same run (they stay merged); a conflict in the first repo names none."""

import json
import os
import subprocess
import sys
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import gitx, worktree, worktree_marks, worktree_merge
from tests.support.tmpdirs import tracked_mkdtemp

T1 = "task-1"
NESTED = "workspace/c"


def sh(*cmd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *cmd], check=True, capture_output=True)


class MergePartialConflict(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(f"{self.m}/{NESTED}")
        os.makedirs(f"{self.t}/.work/s")
        json.dump({"repo": "main", "branch_work": "dev", "nested_repo_dir_prefix": "workspace/"}, open(f"{self.t}/pipeline.local.json", "w"))
        for r in (self.m, f"{self.m}/{NESTED}"):
            sh("-C", r, "init", "-q", "-b", "dev")
            open(f"{r}/f", "w").write("x")
            sh("-C", r, "add", "f")
            sh("-C", r, "commit", "-qm", "i")
        open(f"{self.t}/.work/s/{T1}.md", "w").write(f"Predicted paths: {NESTED}/f f")
        self.r = worktree.create(self.t, "s", T1)

    def edit_job(self, nested_name, main_text):
        """The job edits a file in the nested repo (no conflict) and f in the main repo (conflicts once main moves)."""
        open(f"{self.r['repos'][NESTED]}/{nested_name}", "w").write("job")
        open(f"{self.r['root']}/f", "w").write("job")
        worktree_merge.commit(self.t, "s", T1, "feat(x): job side")
        open(f"{self.m}/f", "w").write(main_text)
        sh("-C", self.m, "commit", "-qam", "main side")

    def test_conflict_in_main_names_the_nested_repo_already_merged(self):
        self.edit_job("g", "main")
        with self.assertRaises(worktree_merge.ConflictError) as ctx:
            worktree_merge.merge(self.t, "s", T1)
        self.assertIn(f"already merged, kept: {NESTED}", str(ctx.exception))
        self.assertTrue(os.path.exists(f"{self.m}/{NESTED}/g"))  # the nested merge stayed

    def test_nested_repo_without_job_commits_is_not_named(self):
        """The job edits only main f; the nested repo has nothing to merge ("nothing"), so a main conflict names no repo."""
        open(f"{self.r['root']}/f", "w").write("job")
        worktree_merge.commit(self.t, "s", T1, "feat(x): job side")
        open(f"{self.m}/f", "w").write("main")
        sh("-C", self.m, "commit", "-qam", "main side")
        with self.assertRaises(worktree_merge.ConflictError) as ctx:
            worktree_merge.merge(self.t, "s", T1)
        self.assertNotIn("already merged", str(ctx.exception))
        self.assertFalse(os.path.exists(f"{self.m}/{NESTED}/g"))  # nothing was merged into the nested repo

    def test_conflict_in_first_repo_names_no_merged_repo(self):
        self.edit_job("g", "main")
        open(f"{self.m}/{NESTED}/g", "w").write("main")  # the nested main moves too: the nested merge conflicts first
        sh("-C", f"{self.m}/{NESTED}", "add", "g")
        sh("-C", f"{self.m}/{NESTED}", "commit", "-qm", "nested main side conflict")
        with self.assertRaises(worktree_merge.ConflictError) as ctx:
            worktree_merge.merge(self.t, "s", T1)
        self.assertNotIn("already merged", str(ctx.exception))

    def squash_with_first_commit(self, first_failure):
        """Merge with the first `commit` call replaced by FIRST_FAILURE(args); every other git call is real.
        The job edits main f only, so main squashes clean and the nested repo has nothing to merge.
        -> (the merge result or the BlockedError raised, the `commit` call count, the pause count)."""
        open(f"{self.r['root']}/f", "w").write("job")
        worktree_merge.commit(self.t, "s", T1, "feat(x): job side")
        real_run = gitx.run
        calls = []

        def flaky_commit(repo, *args, **kw):
            if args[:1] == ("commit",):
                calls.append(args)
                if len(calls) == 1:
                    return first_failure
            return real_run(repo, *args, **kw)

        with unittest.mock.patch.object(gitx, "run", autospec=True, side_effect=flaky_commit), unittest.mock.patch.object(gitx, "time") as clock:
            result: dict | worktree_marks.BlockedError
            try:
                result = worktree_merge.merge(self.t, "s", T1)
            except worktree_marks.BlockedError as err:
                result = err
        return result, len(calls), clock.sleep.call_count

    def dev_commits(self) -> int:
        out = subprocess.run(["git", "-C", self.m, "rev-list", "--count", "dev"], check=True, capture_output=True, text=True)
        return int(out.stdout)

    def test_squash_commit_retries_on_index_lock_and_merges(self):
        """A held index.lock on the squash commit is tried again: the merge ends merged and one new commit lands on dev."""
        before = self.dev_commits()
        lock = subprocess.CompletedProcess([], 128, "", "fatal: Unable to create '.git/index.lock': File exists.")
        result, commit_calls, pauses = self.squash_with_first_commit(lock)
        self.assertEqual(result, {".": "merged", NESTED: "nothing"})
        self.assertEqual(commit_calls, 2)
        self.assertEqual(pauses, 1)
        self.assertEqual(self.dev_commits(), before + 1)

    def test_squash_commit_other_refusal_blocks_after_one_try(self):
        """A commit refused for another reason (no lock) is not retried: one try, BlockedError, no new commit."""
        before = self.dev_commits()
        refused = subprocess.CompletedProcess([], 1, "", "pre-commit hook refused the commit")
        result, commit_calls, pauses = self.squash_with_first_commit(refused)
        self.assertIsInstance(result, worktree_marks.BlockedError)
        self.assertIn("refused", str(result))
        self.assertEqual(commit_calls, 1)
        self.assertEqual(pauses, 0)
        self.assertEqual(self.dev_commits(), before)


class UnmergedDeletedByBase(unittest.TestCase):
    """_unmerged: a job whose changes only touch files base deleted counts as merged (modify/delete conflict); a job that also changes a file base holds stays not merged."""

    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.repo = tracked_mkdtemp()
        sh("-C", self.repo, "init", "-q", "-b", "dev")
        for name in ("f", "g", "h"):
            open(f"{self.repo}/{name}", "w").write("x")
        sh("-C", self.repo, "add", "f", "g", "h")
        sh("-C", self.repo, "commit", "-qm", "i")
        sh("-C", self.repo, "checkout", "-q", "-b", "job")

    def base_deletes_g(self):
        sh("-C", self.repo, "checkout", "-q", "dev")
        sh("-C", self.repo, "rm", "-q", "g")
        sh("-C", self.repo, "commit", "-qm", "base deletes g")

    def test_job_touching_only_base_deleted_files_is_merged(self):
        open(f"{self.repo}/g", "w").write("job")
        sh("-C", self.repo, "commit", "-qam", "job edits g")
        self.base_deletes_g()
        self.assertEqual(worktree_marks.unmerged_commits(self.repo, "job", "dev"), "")

    def test_job_also_changing_a_file_base_holds_stays_unmerged(self):
        open(f"{self.repo}/g", "w").write("job")
        open(f"{self.repo}/h", "w").write("job")
        sh("-C", self.repo, "commit", "-qam", "job edits g and h")
        self.base_deletes_g()
        self.assertIn("not merged", worktree_marks.unmerged_commits(self.repo, "job", "dev"))

    def test_job_adding_a_new_file_next_to_a_base_deleted_one_stays_unmerged(self):
        """The job edits g and adds n; base deletes g. n exists nowhere else, so the branch must not count as merged."""
        open(f"{self.repo}/g", "w").write("job")
        open(f"{self.repo}/n", "w").write("job")
        sh("-C", self.repo, "add", "n")
        sh("-C", self.repo, "commit", "-qam", "job edits g and adds n")
        self.base_deletes_g()
        self.assertIn("not merged", worktree_marks.unmerged_commits(self.repo, "job", "dev"))


if __name__ == "__main__":
    unittest.main()
