"""How a test run keeps to its test worker count, for any test runner: the count goes into the env names the runners read and, for a runner without such a
name, into its command. The runners are data (`WORKER_RUNNERS`, `WORKER_ENV_PINS`); a run that may not keep to its count says so on stderr."""

import os
import re
import shlex
from collections.abc import Mapping
from typing import NamedTuple

from . import gitx
from .configuration import ENV_TEST_WORKERS, PYTEST_XDIST_WORKERS_ENV
from .configuration.gate_runs import MORE_TEST_RUNNERS, OWN_COUNT_RE, WORKER_BY_ENV, WORKER_ENV_PINS, WORKER_RUNNERS

_FILE_WORD = re.compile(r"[^\s=*?\[]*\w\.[A-Za-z]\w*")  # a word with a file name suffix, no glob


class Limited(NamedTuple):
    """A test command with its worker count: the words to run, the env values, and why the count may not hold ("" when it does)."""

    cmd: list[str]
    env: dict[str, str]
    note: str


def runs_tests(text: str, patterns: tuple[str, ...]) -> bool:
    """-> True when command TEXT is a test run: by the project's PATTERNS or by MORE_TEST_RUNNERS."""
    return any(re.match(pattern, text) for pattern in (*patterns, *MORE_TEST_RUNNERS))


def named_files(cmd: list[str]) -> int | None:
    """-> how many files test command CMD names, the most workers it can use; None when that cannot be told: it names none, or a folder too. The word after
    an option may be the option's value, so it does not count."""
    found = 0
    text = shlex.join(cmd)
    end = max((m.end() for pattern, _ in WORKER_RUNNERS if (m := re.match(pattern, text))), default=0)
    words = shlex.split(text[end:]) if end else cmd[1:]
    for before, word in zip(["", *words], words, strict=False):
        if word.startswith("-") or (before.startswith("-") and before != "--" and "=" not in before):
            continue
        if os.path.isdir(word):
            return None
        found += bool(_FILE_WORD.fullmatch(word))
    return found or None


def _pinned(name: str) -> bool:
    """-> True when a tracked file of the repo around the cwd sets the worker count that env NAME would replace."""
    if name not in WORKER_ENV_PINS:
        return False
    specs, pattern = WORKER_ENV_PINS[name]
    top = gitx.try_text(os.getcwd(), "rev-parse", "--show-toplevel").strip()
    found = gitx.try_run(top, "grep", "-qE", "-e", pattern, "--", *specs) if top else None
    return found is not None and found.returncode == 0


def _lower(environ: Mapping[str, str], name: str, count: int) -> bool:
    """-> True when ENVIRON already holds a count for NAME that is not above COUNT."""
    value = environ.get(name, "")
    return value.isdigit() and 0 < int(value) <= count


def limited(cmd: list[str], environ: Mapping[str, str], count: int) -> Limited:
    """-> test command CMD held to COUNT workers. A lower count that ENVIRON or a config file of the repo sets stays: tests may need it."""
    text = shlex.join(cmd)
    how, end = next(((how, m.end()) for pattern, how in WORKER_RUNNERS if (m := re.match(pattern, text))), ("", 0))
    pinned = [name for name in WORKER_ENV_PINS if _pinned(name)]
    names = (ENV_TEST_WORKERS, PYTEST_XDIST_WORKERS_ENV, *WORKER_BY_ENV)
    env = {name: str(count) for name in names if name not in pinned and not _lower(environ, name, count)}
    if OWN_COUNT_RE.search(text):
        return Limited(cmd, env, "the command sets its own worker count")
    if not how:
        return Limited(cmd, env, "this command passes the count on only when its test runner reads it from the environment")
    if how.startswith("-"):
        at = len(shlex.split(text[:end]))
        return Limited([*cmd[:at], how.format(count=count), *cmd[at:]], env, "")
    return Limited(cmd, env, f"the project's configuration sets its own worker count for {how}" if set(how.split()) & set(pinned) else "")
