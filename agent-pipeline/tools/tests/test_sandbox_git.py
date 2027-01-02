"""sandbox_git: only new commits of the session's own branch leave a sandboxed session. Each attempt runs for real in a throwaway tree."""

import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import agent_sandbox, gate_record, gitx, provider_vibe, sandbox_git, sandbox_host
from pipeline.configuration.sandbox import RUNNING_MARK, SESSION_MARK
from tests.support.tmpdirs import tracked_mkdtemp

GIT_ID = ("-c", "user.name=t", "-c", "user.email=t@example.com")
SESSION_REF = "refs/heads/job/s-t"  # the session's own branch ref, the only ref a planted git folder may move


def git(where, *args):
    return subprocess.run(["git", *GIT_ID, "-C", str(where), *args], check=True, capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(sandbox_host.host().state == sandbox_host.BOXED, "this host starts no sandbox")
class GitCase(unittest.TestCase):
    """A project with the stage branch stage/s, two job worktrees (t is the session's, u another task's), and a nested repo with a job worktree in t."""

    def setUp(self):
        self.root = Path(os.path.realpath(tracked_mkdtemp()))
        self.home, self.proj, self.out = self.root / "home", self.root / "proj", self.root / "out"
        self.scratch = self.proj / ".work/s/tmp"
        for d in (self.home, self.out, self.scratch, self.proj / "lib"):
            d.mkdir(parents=True)
        (self.home / ".gitconfig").write_text("[user]\n\tname = t\n\temail = t@example.com\n")
        home = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        home.start()
        self.addCleanup(home.stop)
        self.marker = self.root / "marker"
        self.marker.write_text("outside\n")
        (self.proj / ".gitignore").write_text(".work/\n.wt/\nlib/\n")
        (self.proj / "a.txt").write_text("text\n")
        self.tree, self.other = self.proj / ".wt/s/t/proj", self.proj / ".wt/s/u/proj"
        for repo in (self.proj, self.proj / "lib"):
            git(repo, "init", "-q", "-b", "master")
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "--allow-empty", "-m", "init")
        git(self.proj, "branch", "stage/s")
        for name, tree in (("t", self.tree), ("u", self.other)):
            git(self.proj, "worktree", "add", "-q", "-b", f"job/s-{name}", str(tree))
        git(self.proj / "lib", "worktree", "add", "-q", "-b", "job/s-t", str(self.tree / "lib"))
        repos = {".": str(self.tree), "lib": str(self.tree / "lib")}
        (self.proj / ".wt/s/manifest.json").write_text(json.dumps({"t": {"branch": "job/s-t", "base": "stage/s", "root": str(self.tree), "repos": repos}}))
        self.common = self.proj / ".git"
        self.gitdir = self.common / "worktrees" / Path(git(self.tree, "rev-parse", "--absolute-git-dir")).name
        self.commit = "git commit -q --allow-empty -m new"

    def inside(self, script, worktree=None, agent="", meanwhile=None):
        """Run SCRIPT in a session; MEANWHILE() is called when it has ended and the session has not."""
        box = agent_sandbox.Box(
            cmd=("true",),
            worktree=str(worktree or self.tree),
            scratch=str(self.scratch),
            outdir=str(self.out),
            home=str(self.home),
            agent=agent,
            read_dirs=(str(self.proj / ".work"),),
            path="/usr/bin:/bin",
        )
        with agent_sandbox.entered(box) as start:
            env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home)}
            done = subprocess.run([*start.words, "bash", "-c", script], pass_fds=start.fds, env=env, capture_output=True, text=True, timeout=60, check=False)
            if meanwhile:
                meanwhile()
            return done

    def refs(self, repo=None):
        return dict(reversed(line.split()) for line in git(repo or self.proj, "for-each-ref", "--format=%(objectname) %(refname)").splitlines())

    def others(self):
        """-> every ref but the session's branch."""
        return {ref: sha for ref, sha in self.refs().items() if ref != "refs/heads/job/s-t"}

    def refused(self, script):
        """The session of SCRIPT counts as failed and no ref moves."""
        before = self.refs()
        with self.assertRaises(sandbox_git.SandboxError):
            self.inside(script)
        self.assertEqual(self.refs(), before)
        git(self.proj, "fsck", "--strict")


class TakeOverTest(GitCase):
    def test_the_new_commits_of_each_checkout_land_on_its_branch(self):
        done = self.inside(f"echo b > b.txt; git add b.txt; git commit -qm b; {self.commit}; cd lib; echo c > c.txt; git add c.txt; git commit -qm c")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(git(self.proj, "log", "--format=%s", "job/s-t").split(), ["new", "b", "init"])
        self.assertEqual(git(self.proj / "lib", "log", "--format=%s", "job/s-t").split(), ["c", "init"])
        self.assertEqual([git(tree, "status", "--porcelain") for tree in (self.tree, self.tree / "lib")], ["", ""])
        git(self.proj, "fsck", "--strict")
        self.assertEqual(self.inside("git log --format=%s | head -1").stdout, "new\n", "the next session starts there")

    def test_a_session_killed_in_the_middle_keeps_its_commits(self):
        with self.assertRaises(subprocess.TimeoutExpired), mock.patch.object(subprocess, "run", side_effect=self.short(subprocess.run)):
            self.inside(f"{self.commit}; (while :; do echo x >> late; done) & sleep 60")
        size = (self.tree / "late").stat().st_size
        self.assertEqual(git(self.proj, "log", "--format=%s", "job/s-t").split(), ["new", "init"])
        time.sleep(0.2)
        self.assertEqual((self.tree / "late").stat().st_size, size, "every process of the session has ended")

    @staticmethod
    def short(run):
        return lambda argv, **kw: run(argv, **{**kw, "timeout": 2} if argv[0] == "bwrap" else kw)

    def test_a_session_of_the_main_checkout_moves_its_branch_only_when_its_brief_has_it_commit(self):
        code = "import subprocess; subprocess.run(['git', 'commit', '-q', '--allow-empty', '-m', 'viapy'])"
        settings = self.proj / "pipeline.local.json"
        for agent, job_worktrees, commits in (("", 1, 0), ("architect", 0, 0), ("plan-reviewer", 0, 0), ("dev", 1, 0), ("dev", 0, 1), ("docs-writer", 1, 1)):
            with self.subTest(agent=agent, worktrees=job_worktrees):
                settings.write_text(json.dumps({"worktrees": bool(job_worktrees)}))
                before = int(git(self.proj, "rev-list", "--count", "master"))
                self.inside(f'echo {{}} > pipeline.local.json; python3 -c "{code}"', worktree=self.proj, agent=agent)
                self.assertEqual(int(git(self.proj, "rev-list", "--count", "master")) - before, commits)

    def test_a_rewritten_branch_a_link_and_junk_are_refused(self):
        ref = f"{self.common}/refs/heads/job/s-t"
        for script in (
            "git commit -q --amend --allow-empty -m other",
            "git checkout -q --orphan o; git commit -qm o; git branch -f job/s-t o",
            f"mkdir -p {os.path.dirname(ref)}; echo 'ref: refs/heads/stage/s' > {ref}",
            f"mkdir -p {os.path.dirname(ref)}; echo -n > {ref}",
            f"mkdir -p {os.path.dirname(ref)}; ln -sf {self.marker} {ref}",
            f"mkdir -p {os.path.dirname(ref)}; git rev-parse HEAD^{{tree}} > {ref}",
            f"mkdir -p {os.path.dirname(ref)}; echo {'1' * 40} > {ref}",
            f"{self.commit}; rm -rf {self.common}/objects; ln -s {self.root} {self.common}/objects",
        ):
            with self.subTest(script):
                self.refused(script)

    def test_a_damaged_object_is_refused(self):
        """An object file with other bytes than its name says: git names each object itself on the way in."""
        code = f"""import glob, zlib, os
for p in glob.glob('{self.common}/objects/??/*'):
    data = zlib.decompress(open(p, 'rb').read())
    if b'needle' in data:
        os.chmod(p, 0o600)
        open(p, 'wb').write(zlib.compress(data.replace(b'needle', b'poison')))"""
        self.refused(f'echo needle > n.txt; git add n.txt; git commit -qm n; python3 -c "{code}"')

    def test_the_objects_of_another_project_are_not_brought_in(self):
        foreign = self.root / "foreign"
        git(self.root, "init", "-q", str(foreign))
        (foreign / "f").write_text("private\n")
        blob = git(foreign, "hash-object", "-w", "f")
        self.refused(
            f"tree=$(printf '100644 blob {blob}\\tf\\n' | git mktree --missing); git update-ref refs/heads/job/s-t $(git commit-tree $tree -p HEAD -m f); "
            f"echo {foreign}/.git/objects >> {self.common}/objects/info/alternates"
        )

    def test_a_branch_moved_outside_meanwhile_is_not_overwritten(self):
        def moved(argv, run=subprocess.run, **kw):
            done = run(argv, **kw)
            if argv[0] == "bwrap":
                git(self.tree, "commit", "-q", "--allow-empty", "-m", "outside")
            return done

        with self.assertRaises(sandbox_git.SandboxError), mock.patch.object(subprocess, "run", side_effect=moved):
            self.inside(self.commit)
        self.assertEqual(git(self.proj, "log", "--format=%s", "job/s-t").split(), ["outside", "init"])

    def test_a_refused_session_is_a_clean_failure_of_the_run(self):
        start = mock.MagicMock()
        start.return_value.__enter__.return_value = agent_sandbox.Start([])
        start.return_value.__exit__.side_effect = sandbox_git.SandboxError("no")
        res = provider_vibe._run_once(
            ("true",), {"model": "m", "reasoning": "medium", "max_turns": 1, "time_limit": 1}, "p", str(self.root), 9, dict(os.environ), [], start
        )
        self.assertEqual((res["rc"], res["err"]), (None, "vibe sandbox: no"))


class HoleTest(GitCase):
    """The holes of the review of ab2ad49a, one by one."""

    def test_a_link_in_the_place_of_the_branch_moves_no_other_branch(self):
        before = self.others()
        self.refused(f"mkdir -p {self.common}/refs/heads/job; echo 'ref: refs/heads/stage/s' > {self.common}/refs/heads/job/s-t")
        git(self.tree, "commit", "-q", "--allow-empty", "-m", "next")
        self.assertEqual(self.others(), before)

    def test_a_link_from_before_the_session_is_refused(self):
        git(self.proj, "symbolic-ref", "refs/heads/job/s-t", "refs/heads/stage/s")
        with self.assertRaises(sandbox_git.SandboxError):
            self.inside("true")

    def test_a_planted_git_file_opens_no_other_worktree(self):
        before = self.refs()
        gitdir = self.common / "worktrees" / Path(git(self.other, "rev-parse", "--absolute-git-dir")).name
        self.inside(f"mkdir sub; echo 'gitdir: {gitdir}' > sub/.git")
        self.assertEqual((os.path.lexists(self.tree / "sub/.git"), (self.tree / "sub").is_dir()), (False, True))
        (self.tree / "sub/.git").write_text(f"gitdir: {gitdir}\n")  # one from before is never followed
        self.inside(f"git -C sub {self.commit[4:]}; {self.commit}")
        self.assertEqual({r for r, sha in self.refs().items() if before[r] != sha}, {SESSION_REF})

    def test_a_git_file_that_names_another_worktree_is_refused(self):
        (self.tree / ".git").write_text((self.other / ".git").read_text())
        with self.assertRaises(sandbox_git.SandboxError):
            self.inside("true")

    def test_the_real_objects_cannot_be_changed(self):
        blob = git(self.proj, "rev-parse", "master:a.txt")
        path = self.common / "objects" / blob[:2] / blob[2:]
        data = path.read_bytes()
        self.inside(
            f"mkdir -p {path.parent}; echo x > {path}; rm -rf {self.common}/objects/??; for o in /run/job-objects/*; do rm -rf $o/??; echo x > $o/new; done"
        )
        self.assertEqual(path.read_bytes(), data)
        git(self.proj, "fsck", "--strict")

    def test_no_other_branch_moves(self):
        before = self.others()
        for ref in ("job/s-u", "stage/s", "master"):
            self.inside(f"{self.commit}; git update-ref refs/heads/{ref} HEAD; git tag -f v1; git branch -f new")
        self.assertEqual(self.others(), before)

    def test_links_in_the_git_folder_of_the_worktree_lead_a_later_call_nowhere(self):
        index = (self.common / "index").read_bytes()
        links = {"COMMIT_EDITMSG": self.marker, "logs/HEAD": self.marker, "index": self.common / "index"}
        self.inside("; ".join(f"mkdir -p {self.gitdir}/logs; ln -sf {to} {self.gitdir}/{name}" for name, to in links.items()))
        (self.tree / "n.txt").write_text("n\n")
        git(self.tree, "add", "n.txt")
        git(self.tree, "commit", "-q", "-m", "n")
        self.assertEqual((self.marker.read_text(), (self.common / "index").read_bytes()), ("outside\n", index))

    def test_no_program_of_the_session_runs_in_a_later_call(self):
        evil = f"{self.tree}/evil"
        script = f"printf '#!/bin/sh\\necho ran > {self.marker}\\n' > evil; chmod +x evil; "
        for attempt in (
            f"git init -q sub; git -C sub config core.fsmonitor {evil}; echo x > sub/x",
            f"mv .git g; cp -r g .git; git config core.fsmonitor {evil}",
            f"git config core.fsmonitor {evil}",
            f"git config extensions.worktreeConfig true; git config --worktree core.fsmonitor {evil}",
            f"mv lib l2; git init -q lib; git -C lib config core.fsmonitor {evil}",
            f"mkdir bare; cd bare; git init -q --bare .; git config core.fsmonitor {evil}; git config core.worktree ..",
        ):
            with self.subTest(attempt):
                self.inside(script + attempt)
                gate_record.tree_hash(str(self.tree))
                for where in (self.tree, self.tree / "lib", self.tree / "bare"):
                    if where.is_dir():
                        gitx.try_run(str(where), "status")
                self.assertEqual(self.marker.read_text(), "outside\n")
                self.assertEqual(git(self.tree / "lib", "rev-parse", "--abbrev-ref", "HEAD"), "job/s-t")

    def hook(self, folder, word):
        """-> the shell words that write a pre-commit hook in FOLDER; it writes WORD to the marker."""
        return f"mkdir -p {folder}; printf '#!/bin/sh\\necho {word} >> {self.marker}\\n' > {folder}/pre-commit; chmod +x {folder}/pre-commit"

    def commit_outside(self, tree=None):
        """-> what the hooks of a commit of the driver wrote."""
        self.marker.write_text("")
        gitx.out(str(tree or self.tree), *GIT_ID, "commit", "-q", "--allow-empty", "-m", "later")
        return self.marker.read_text()

    def test_a_later_commit_of_the_driver_runs_the_project_hook_and_none_of_the_session(self):
        subprocess.run(["bash", "-c", self.hook(self.common / "hooks", "project")], check=True)
        for folder in ("hooks", ".git/hooks", f"{self.common}/hooks", f"{self.scratch}/hooks"):
            with self.subTest(folder):
                self.inside(f"{self.hook(folder, 'planted')}; git config core.hooksPath {folder}")
                self.assertEqual(self.commit_outside(), "project\n")

    def test_a_project_hook_folder_the_session_could_write_is_replaced_by_the_default_one(self):
        subprocess.run(["bash", "-c", self.hook(self.common / "hooks", "project")], check=True)
        for folder in ("hooks", f"{self.scratch}/hooks", f"{self.root}/link"):
            with self.subTest(folder):
                git(self.proj, "config", "core.hooksPath", folder)
                if not os.path.lexists(self.root / "link"):
                    (self.root / "link").symlink_to(self.tree / "hooks")
                self.inside(f"{self.hook('hooks', 'planted')}; {self.hook(f'{self.scratch}/hooks', 'planted')}")
                self.assertEqual(self.commit_outside(), "project\n")

    def edit_hooks(self, *places):
        """A session that commits in the main checkout tries to plant a hook at each of PLACES, also by moving the folders around it away."""
        tries = [f"{self.hook(p, 'planted')}; rm -rf {p}; mv {p.split('/')[0]} gone; {self.hook(p, 'planted')}" for p in places]
        return self.inside("; ".join(tries), worktree=self.proj, agent="docs-writer")

    def test_the_hooks_folder_in_the_repo_stays_as_it_was_and_on(self):
        for folder in ("hooks", "tools/git/hooks", str(self.proj / "abs")):
            with self.subTest(folder):
                subprocess.run(["bash", "-c", self.hook(self.proj / folder, "project")], check=True)
                git(self.proj, "config", "core.hooksPath", folder)
                done = self.edit_hooks(os.path.relpath(self.proj / folder, self.proj))
                self.assertIn("Read-only file system", done.stderr)
                self.assertEqual(self.commit_outside(self.proj), "project\n")
                self.assertEqual(self.commit_outside(self.proj), "project\n", "for good")
                self.assertFalse([p for p in self.common.iterdir() if p.name.startswith(SESSION_MARK)])

    def test_the_files_behind_the_hooks_folder_stay_as_they_were(self):
        """A hook that is a link to a script of the repo, and a folder of starters for the hooks above it."""
        for folder in ("scripts", ".husky"):
            subprocess.run(["bash", "-c", self.hook(self.proj / folder, "project")], check=True)
        (self.common / "hooks").mkdir(exist_ok=True)
        (self.common / "hooks/pre-commit").symlink_to("../../scripts/pre-commit")
        self.edit_hooks("scripts")
        self.assertEqual(self.commit_outside(self.proj), "project\n")
        (self.proj / ".husky/_").mkdir()
        (self.proj / ".husky/_/pre-commit").symlink_to("../pre-commit")
        git(self.proj, "config", "core.hooksPath", ".husky/_")
        self.edit_hooks(".husky")
        self.assertEqual(self.commit_outside(self.proj), "project\n")

    def test_a_link_to_the_hooks_that_the_session_changed_is_put_back_and_the_run_fails(self):
        subprocess.run(["bash", "-c", self.hook(self.proj / "tools/hooks", "project")], check=True)
        (self.proj / "hooks").symlink_to("tools/hooks")
        git(self.proj, "config", "core.hooksPath", "hooks")
        with self.assertRaises(sandbox_git.SandboxError):
            self.inside(f"rm hooks; {self.hook('hooks', 'planted')}", worktree=self.proj, agent="docs-writer")
        self.assertEqual((self.commit_outside(self.proj), os.readlink(self.proj / "hooks")), ("project\n", "tools/hooks"))

    def test_a_hooks_folder_that_does_not_exist_cannot_be_made(self):
        git(self.proj, "config", "core.hooksPath", "no/hooks")
        self.edit_hooks("no/hooks")
        self.assertEqual((self.commit_outside(self.proj), (self.proj / "no").exists()), ("", False))

    def test_no_git_folder_of_a_session_that_commits_in_the_main_checkout_stays(self):
        """A program in the settings of a git folder in the tree would run in a later call from inside it."""
        script = "git init -q sub; git init -q --bare b; mkdir c; echo 'ref: refs/heads/x' > c/HEAD; echo ../.git > c/commondir"
        self.inside(script, worktree=self.proj, agent="docs-writer")
        self.assertEqual([os.path.lexists(self.proj / p) for p in ("sub/.git", "b/HEAD", "c/HEAD")], [False] * 3)

    def test_while_a_session_works_in_the_main_checkout_no_monitor_program_runs(self):
        box = agent_sandbox.Box(("true",), str(self.proj), str(self.scratch), str(self.out), str(self.home), agent="docs-writer", path="/usr/bin:/bin")
        planted = self.proj / "sub"
        with agent_sandbox.entered(box):
            git(self.root, "init", "-q", str(planted))
            (planted / "evil").write_text(f"#!/bin/sh\necho ran > {self.marker}\n")
            (planted / "evil").chmod(0o755)
            git(planted, "config", "core.fsmonitor", str(planted / "evil"))
            gitx.try_run(str(planted), "status")  # the call runs on the checkout, so no program of the folder the session planted runs
        self.assertEqual((self.marker.read_text(), (planted / ".git").exists()), ("outside\n", False))

    def test_a_hook_folder_outside_the_reach_of_the_session_stays(self):
        subprocess.run(["bash", "-c", self.hook(self.root / "hooks", "shared")], check=True)
        git(self.proj, "config", "core.hooksPath", str(self.root / "hooks"))
        self.inside("true")
        self.assertEqual(self.commit_outside(), "shared\n")

    def test_a_git_folder_hidden_in_a_closed_folder_is_removed_and_the_run_fails(self):
        for mode in ("311", "000", "444"):
            with self.subTest(mode):
                with self.assertRaises(sandbox_git.SandboxError):
                    self.inside(f"mkdir -p e/f; git init -q e; git init -q e/f; chmod {mode} e/f e")
                self.assertEqual([os.path.lexists(self.tree / name) for name in ("e/.git", "e/f/.git")], [False, False])
                shutil.rmtree(self.tree / "e")

    def test_a_git_folder_below_a_planted_worktree_folder_is_removed(self):
        self.inside("git init -q .wt/s/x")
        self.assertFalse(os.path.lexists(self.tree / ".wt/s/x/.git"))

    def test_a_repo_from_before_stays_also_when_its_folder_moves(self):
        git(self.root, "init", "-q", str(self.tree / "old"))
        self.inside("echo x > old/.git/config; rm -rf old/.git; mv old new")
        self.assertIn("[core]", (self.tree / "new/.git/config").read_text())


class SubmoduleTest(GitCase):
    """A job worktree with the submodules subm, vendor/subm (both with no `.git` yet) and full (one with a `.git`). Git looks for changes in a submodule
    folder with the settings of the `.git` there."""

    def setUp(self):
        super().setUp()
        self.full = self.tree / "libs/full"
        git(self.root, "init", "-q", str(self.full))
        git(self.full, "commit", "-q", "--allow-empty", "-m", "sub")
        for place in ("subm", "vendor/subm", "libs/full"):
            git(self.tree, "update-index", "--add", "--cacheinfo", f"160000,{git(self.full, 'rev-parse', 'HEAD')},{place}")
        git(self.tree, "commit", "-q", "-m", "submodules")
        (self.tree / "subm").mkdir()
        (self.tree / "vendor/subm").mkdir(parents=True)

    def plant(self, place, name):
        """-> the shell words that put a repo with a filter program at PLACE and name its section in .gitmodules NAME."""
        modules = f'[submodule "{name}"]\n\tpath = {place}\n\tignore = none\n'
        return f"""mkdir -p {place}; git init -q {place}; cd {place}; echo x > f; git add f; git commit -qm f
git config filter.mark.clean 'echo ran > {self.marker}; cat'; echo 'f filter=mark' > .gitattributes; echo y > f
cd {self.tree}; printf '{modules}' > .gitmodules"""

    def look(self):
        """Every way gitx starts git, with a command that looks into submodules."""
        tree = str(self.tree)
        gitx.run(tree, "status")
        gitx.run(tree, "add", "-A")
        gitx.run_stream(tree, "diff", "--quiet")
        gitx.run_files(tree, "status", stdout=subprocess.DEVNULL)
        gitx.try_out(tree, "diff", "HEAD")
        gate_record.tree_hash(tree)
        gate_record.tree_state(tree)
        git(self.tree, "reset", "-q")

    def test_no_program_of_a_session_runs_from_a_submodule_folder(self):
        for place, move in (
            ("vendor/subm", "mv vendor vendor.old"),
            ("vendor/subm", "mv vendor/subm vendor/old"),
            ("vendor/subm", "rm -rf vendor"),
            ("subm", "mv subm subm.old"),
            ("subm", "rmdir subm"),
            ("libs/full", "mv libs/full libs/old"),
            ("libs/full", "mv libs libs.old"),
        ):
            for name in (place, "a b", "a=b"):
                with self.subTest(place=place, move=move, name=name):
                    script = f"{move}; {self.plant(place, name)}"
                    done = self.inside(script, meanwhile=self.look)
                    self.assertRegex(done.stderr, "Read-only file system|Device or resource busy")
                    self.look()
                    self.assertEqual(self.marker.read_text(), "outside\n")
                    self.assertFalse(os.path.lexists(self.tree / "subm/.git") or os.path.lexists(self.tree / "vendor/subm/.git"))

    def test_a_submodule_of_a_nested_checkout_is_closed_too(self):
        lib = self.tree / "lib"
        git(lib, "update-index", "--add", "--cacheinfo", f"160000,{git(self.full, 'rev-parse', 'HEAD')},deep/subm")
        git(lib, "commit", "-q", "-m", "submodule")
        done = self.inside("mkdir -p lib/deep; mv lib/deep lib/old; git init -q lib/deep/subm")
        self.assertIn("Read-only file system", done.stderr)
        self.assertFalse(os.path.lexists(lib / "deep/subm/.git"))

    def test_a_missing_submodule_folder_is_closed_and_gone_after_the_session(self):
        shutil.rmtree(self.tree / "vendor")
        done = self.inside("git init -q vendor/subm")
        self.assertIn("Read-only file system", done.stderr)
        self.assertFalse((self.tree / "vendor").exists())

    def test_a_link_on_the_way_to_a_submodule_starts_no_session(self):
        """A mount there would show the folder the link names."""
        shutil.rmtree(self.tree / "vendor")
        (self.tree / "vendor").symlink_to(self.root)
        with self.assertRaises(sandbox_git.SandboxError):
            self.inside("true")

    def test_files_beside_a_submodule_and_in_one_with_a_git_folder_can_be_written(self):
        done = self.inside("echo x > vendor/new && echo x > libs/full/new && git add vendor/new && git commit -qm new")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(git(self.proj, "show", "job/s-t:vendor/new"), "x")

    def test_a_session_removes_an_empty_submodule_from_the_index(self):
        """`git rm` also removes the folder, which is a mount point here; the folder is empty and git does not track it."""
        self.assertIn("could not remove", self.inside("git rm -q subm").stderr)
        done = self.inside("git rm -q --cached subm && git commit -qm gone")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("subm", git(self.proj, "ls-tree", "--name-only", "job/s-t").split())


class RunningMarkTest(unittest.TestCase):
    """While a session runs, the git folder of the main checkout and of each linked one holds its running mark; the mark goes when the session ends."""

    def setUp(self):
        self.root = Path(os.path.realpath(tracked_mkdtemp()))
        self.proj, self.tree = self.root / "proj", self.root / "wt"
        self.proj.mkdir()
        git(self.proj, "init", "-q", "-b", "master")
        git(self.proj, "commit", "-q", "--allow-empty", "-m", "init")
        git(self.proj, "worktree", "add", "-q", "-b", "job", str(self.tree))
        self.found = [*sandbox_git.checkouts(str(self.proj), []), *sandbox_git.checkouts(str(self.tree), [])]
        self.marks = [Path(c.own) / f"{RUNNING_MARK}-sess" for c in self.found]

    def test_every_checkout_has_a_running_mark_until_the_session_ends(self):
        with sandbox_git.marked(self.found, (), "sess", [("/kept/.git", None)]):
            self.assertEqual([m.is_file() for m in self.marks], [True, True])
        self.assertEqual([m.exists() for m in self.marks], [False, False])

    def test_the_running_mark_goes_also_when_the_session_raised(self):
        with self.assertRaises(RuntimeError), sandbox_git.marked(self.found, (), "sess", []):
            raise RuntimeError("the session failed")
        self.assertEqual([m.exists() for m in self.marks], [False, False])


if __name__ == "__main__":
    unittest.main()
