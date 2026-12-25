"""The outside world of the later.md loop as one injected bundle: git, the command runner, the model session, the notification sender and the clock. No field has a default, so a real call is reachable only through the entry point that builds the bundle."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True, slots=True)
class LoopPorts:
    """git(args, cwd) gives the stdout text; command(args, cwd, env, log_path) gives the exit code; session(prompt, cwd, env) runs one model session with env added to its environment and gives the usage dict; send(text) gives True when the text was sent; now() gives the current aware datetime."""

    git: Callable[[Sequence[str], Path], str]
    command: Callable[[Sequence[str], Path, Mapping[str, str] | None, Path], int]
    session: Callable[[str, Path, Mapping[str, str]], dict[str, float]]
    send: Callable[[str], bool]
    now: Callable[[], datetime]
