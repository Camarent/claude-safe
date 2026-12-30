"""The git side of the backlog.md loop: the checkout state the wake reads, the save of leftover changes on the stage branch (park) and the fast-forward of the release branch (update_release).

Every action returns "" when it did its job, else the reason it did not act. None of them reset, stash or check out a file: a failed step leaves the checkout and every file as they were."""

from pathlib import Path

from . import gitx
from .configuration import BACKLOG_WIP_SUBJECT, GIT_NETWORK_TIMEOUT_S, project
from .configuration import release_branch as detect_release_branch
from .configuration import work_branch as detect_work_branch

DETACHED = "HEAD"  # what `git rev-parse --abbrev-ref HEAD` prints on a detached checkout


class BacklogGit:
    """The checkout of REPO as the backlog.md loop sees it. RELEASE names the release branch; None detects it from the project setting and git."""

    def __init__(self, repo: str | Path, release: str | None = None) -> None:
        self.repo = str(repo)
        self._release = release

    def release_branch(self) -> str:
        """-> the release branch of the checkout: the name given at construction, else the detected one."""
        return self._release or detect_release_branch(self.repo, project(self.repo))

    def branch(self) -> str:
        """-> the branch the checkout is on (`HEAD` when detached). Raises RuntimeError when git cannot tell."""
        return gitx.out(self.repo, "rev-parse", "--abbrev-ref", "HEAD")

    def is_dirty(self) -> bool:
        """-> True when the checkout has a tracked or untracked change. Raises RuntimeError when git cannot tell."""
        return bool(gitx.out(self.repo, "status", "--porcelain"))

    def work_branch(self, batch: str) -> str:
        """-> the work branch of BATCH: the cfg `branch_work` template with the batch as its feature."""
        return detect_work_branch(project(self.repo), batch)

    def has_unmerged(self, work: str) -> bool:
        """-> True when the branch WORK exists and the release branch never held its work.

        A squash merge leaves no ancestry, so the branch counts as merged when a merge of it changes nothing on the release branch,
        or changed nothing at an earlier commit there that touched the branch's files: a later change of the same file does not undo the merge."""
        rel = self.release_branch()
        if not gitx.try_text(self.repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{work}"):
            return False
        base = gitx.try_text(self.repo, "merge-base", rel, work).strip()
        files = gitx.try_text(self.repo, "diff", "--name-only", "--no-renames", "-z", base, work).split("\0")[:-1] if base else []
        later = gitx.try_text(self.repo, "--literal-pathspecs", "rev-list", f"{base}..{rel}", "--", *files).split() if files else []
        return not any(self._holds(commit, work) for commit in (rel, *later))

    def is_merged(self, work: str) -> bool:
        """-> True when the branch WORK has commits of its own since it left the release branch, and the release branch holds them.
        A branch with none is merged when a merge commit there took its tip (`git merge --no-ff`). Else it is fresh or fast-forwarded: nothing tells
        the two apart, so it is False."""
        ref, rel = f"refs/heads/{work}", self.release_branch()
        own = gitx.try_text(self.repo, "rev-list", "--count", f"{rel}..{ref}").strip()
        if own == "0":
            tip = gitx.try_text(self.repo, "rev-parse", ref).strip()
            merges = gitx.try_text(self.repo, "rev-list", "--first-parent", "--merges", "--parents", f"{tip}..{rel}").splitlines()
            return any(tip in line.split()[2:] for line in merges)  # words: the merge, its first parent (the release branch), the merged tips
        return own != "" and not self.has_unmerged(work)

    def _holds(self, commit: str, work: str) -> bool:
        """-> True when a merge of the branch WORK into COMMIT changes nothing. A conflict, or a git that cannot tell, is False."""
        merged = gitx.try_text(self.repo, "merge-tree", "--write-tree", commit, work).splitlines()
        return bool(merged) and merged[0] == gitx.try_text(self.repo, "rev-parse", f"{commit}^{{tree}}").strip()

    def park(self, work: str) -> str:
        """Save the leftover changes of the batch branch WORK on WORK and leave the checkout on the release branch.
        A checkout on any other branch, a detached HEAD, changes on the release branch are refused (nothing is saved). A missing release branch is refused before any change. A failed switch undoes the save. -> "" or the reason."""
        rel = self.release_branch()
        ref = gitx.try_run(self.repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{rel}")
        if ref is None or ref.returncode:
            return f"release branch {rel} does not exist in {self.repo}: nothing saved"
        try:
            cur = self.branch()
            if cur == DETACHED:
                return f"detached HEAD in {self.repo}: nothing saved"
            if cur not in (work, rel):
                return f"branch {cur} in {self.repo} is not the batch branch {work}: nothing saved"
            dirty = self.is_dirty()
            if dirty and cur == rel:
                return f"changes on the release branch {rel} in {self.repo}: nothing saved"
            if dirty:
                self._save_and_switch(rel)
            elif cur != rel:
                gitx.out(self.repo, "switch", rel)
        except RuntimeError as e:
            return str(e)
        return ""

    def update_release(self) -> str:
        """Fast-forward the release branch to its origin copy. Without an origin it does nothing. A diverged branch is refused by the fast-forward-only merge, and nothing changes. -> "" or the reason."""
        if (r := gitx.try_run(self.repo, "remote", "get-url", "origin")) is None or r.returncode:
            return ""
        rel = self.release_branch()
        try:
            if self.branch() != rel:
                return f"not on the release branch {rel} in {self.repo}: nothing updated"
            gitx.out(self.repo, "fetch", "-q", "origin", rel, timeout=GIT_NETWORK_TIMEOUT_S)
            gitx.out(self.repo, "merge", "--ff-only", "-q", f"origin/{rel}")
        except RuntimeError as e:
            return str(e)
        return ""

    def _save_and_switch(self, rel: str) -> None:
        """Commit every leftover change, tracked and untracked, on the current branch with BACKLOG_WIP_SUBJECT, then switch to REL. A failed commit gives the index back as it was (its tree was written first). A failed switch also moves the branch back to its prior sha and gives the index back, so the commit is undone. The files are never touched."""
        index = gitx.out(self.repo, "write-tree")
        head = gitx.out(self.repo, "rev-parse", "HEAD")
        try:
            gitx.out(self.repo, "add", "-A")
            gitx.out(self.repo, "commit", "-q", "-m", BACKLOG_WIP_SUBJECT)
        except RuntimeError:
            gitx.out(self.repo, "read-tree", index)
            raise
        try:
            gitx.out(self.repo, "switch", rel)
        except RuntimeError:
            gitx.out(self.repo, "update-ref", "HEAD", head)
            gitx.out(self.repo, "read-tree", index)
            raise
