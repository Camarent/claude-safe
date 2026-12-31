"""The retro of a backlog-loop batch: a script writes the numbers; one headless session files a task per cause, only when a signal trips. It fixes nothing."""

import os
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from .backlog_file import unknown_task
from .backlog_ports import CommandPort
from .configuration import FIX_TASK_RE, backlog_loop

SIGNAL_RE = re.compile(backlog_loop.BACKLOG_RETRO_SIGNAL_RE)
ANSWER_RE = re.compile(FIX_TASK_RE)
REASON_TAIL_CHARS = 200  # the end of a failed command's output kept in the reason


def numbers_files(batch_dir: Path) -> list[Path]:
    """The retro numbers files the driver wrote for the batch's stage and its phases, sorted; [] when none."""
    return sorted(batch_dir.rglob(backlog_loop.BACKLOG_RETRO_NUMBERS_FILE))


def has_signal(numbers_file: Path) -> bool:
    """True when the file holds at least one tripped signal line; 'nothing tripped' does not match."""
    return any(SIGNAL_RE.match(line) for line in numbers_file.read_text(encoding="utf-8").splitlines())


def _log_tail(log: Path) -> str:
    """The end of the numbers command's output log, stripped, kept to REASON_TAIL_CHARS."""
    return log.read_text(encoding="utf-8", errors="replace").strip()[-REASON_TAIL_CHARS:]


def _ensure_numbers(batch_dir: Path, command: Sequence[str], run_command: CommandPort) -> str | None:
    """Run the retro numbers command when no numbers file exists yet -> None, or the reason it failed. Its output goes to the numbers log."""
    if numbers_files(batch_dir):
        return None
    folder = batch_dir / backlog_loop.BACKLOG_RETRO_DIR
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / backlog_loop.BACKLOG_RETRO_NUMBERS_LOG
    try:
        code = run_command(list(command), batch_dir, None, log)
    except OSError as err:
        return f"retro numbers command {command[0]!r} could not start: {err}"
    if code != 0:
        return f"retro numbers command exit {code}: {_log_tail(log)}"
    if not numbers_files(batch_dir):
        return "retro numbers command wrote no numbers file"
    return None


def _unanswered(causes: Path, environ: Mapping[str, str]) -> str | None:
    """-> why the causes file of a session is not complete: missing, empty, or a line with no task and no reason,
    or with a task no backlog has. None when it is."""
    lines = [line for line in causes.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()] if causes.is_file() else []
    if not lines:
        return "retro session wrote no causes"
    bare = [line for line in lines if not ANSWER_RE.search(line) or unknown_task(line, (causes.parent,), environ)]
    return f"retro causes with no known task and no reason: {'; '.join(bare)[:REASON_TAIL_CHARS]}" if bare else None


def run_retro(batch_dir: Path, command: Sequence[str], session: Callable[[str], str | None], run_command: CommandPort) -> str | None:
    """Retro of one batch: the numbers (command through run_command, only when no file exists), then one session when a file has a tripped signal and no causes file exists.

    session(prompt) runs the headless session and returns a reason on failure, None on success. -> None when nothing failed; otherwise the reason. Never raises."""
    try:
        reason = _ensure_numbers(batch_dir, command, run_command)
    except OSError as err:
        return f"retro numbers folder unreadable: {err}"
    if reason:
        return reason
    causes = batch_dir / backlog_loop.BACKLOG_RETRO_DIR / backlog_loop.BACKLOG_RETRO_CAUSES_FILE
    try:
        files = numbers_files(batch_dir)
        tripped = not causes.exists() and any(has_signal(f) for f in files)
    except (OSError, UnicodeDecodeError) as err:
        return f"retro numbers unreadable: {err}"
    if not tripped:
        return None
    prompt = backlog_loop.BACKLOG_RETRO_PROMPT.format(numbers=", ".join(str(f) for f in files), causes=causes)
    try:
        return session(prompt) or _unanswered(causes, os.environ)
    except Exception as err:  # noqa: BLE001  # KEEP: the session boundary: any failure becomes a reason so the batch still ends
        return f"retro session failed: {err!r}"
