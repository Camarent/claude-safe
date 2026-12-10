"""A throwaway git repo with committed files, for gate-record and gate-timing tests."""

import os

from tests.support.gitrepo import git


def make_repo(root, files):
    """git init in a new dir root with files committed (one commit) -> root."""
    os.makedirs(root)
    git(root, "init", "-q")
    for name, text in files.items():
        with open(os.path.join(root, name), "w", encoding="utf-8") as f:
            f.write(text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root
