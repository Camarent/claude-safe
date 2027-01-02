"""A throwaway git repo with committed files, and the record of a run by a gate step, for gate-record and gate-timing tests."""

import os
from unittest import mock

from pipeline import gate_record
from pipeline.configuration import ENV_GATE_RUN, GATE_KIND_TASK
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


def gate_run(repo, argv, rc=0, run="one gate run", **kw):
    """Record a run of ARGV (a list, or a gate command as a shell string) in the folder REPO, as a gate step of the driver does. Calls with the same RUN
    are commands of one gate run; RUN "" is a run of a session."""
    argv = gate_record.shell_argv(argv) if isinstance(argv, str) else argv
    with mock.patch.dict(os.environ, {ENV_GATE_RUN: run}):
        gate_record.record(repo, argv, rc, **{"kind": GATE_KIND_TASK, **kw})
