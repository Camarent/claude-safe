"""Git helpers for tests that build a throwaway repo."""

import atexit
import shutil
import subprocess
import tempfile
from functools import cache

SESSION_TMP = tempfile.gettempdir()  # read at import, during collection: a test's own scratch folder is gone after that test


def git(d, *args, check=True):
    """Run `git -C d args` with a fixed identity; -> stripped stdout. check=False tolerates a failing command (the output is then often empty)."""
    return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, text=True, check=check).stdout.strip()


@cache
def template_repo() -> str:
    """Path of an unborn git repo, built once per process and removed when the process exits. Copy it with fresh_repo; never write into it."""
    d = tempfile.mkdtemp(prefix="gitrepo-template-", dir=SESSION_TMP)
    atexit.register(shutil.rmtree, d, True)
    subprocess.run(["git", "init", "-q", d], check=True, capture_output=True)
    return d


def fresh_repo(dest: str, branch: str) -> str:
    """Copy the template to dest (must not exist yet), point HEAD at branch; -> dest. The copy shares no files with the template or other copies."""
    shutil.copytree(template_repo(), dest)
    git(dest, "symbolic-ref", "HEAD", f"refs/heads/{branch}")
    return dest
