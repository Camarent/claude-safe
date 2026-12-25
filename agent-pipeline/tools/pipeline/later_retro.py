"""The retro of a later-loop batch: a script writes the numbers; one headless session names causes only when a signal trips."""

import re
from collections.abc import Callable, Sequence
from pathlib import Path

from .configuration import later_loop
from .later_ports import CommandPort

SIGNAL_RE = re.compile(later_loop.LATER_RETRO_SIGNAL_RE)
REASON_TAIL_CHARS = 200  # the end of a failed command's output kept in the reason


def numbers_files(batch_dir: Path) -> list[Path]:
    """The retro numbers files the driver wrote for the batch's stage and its phases, sorted; [] when none."""
    return sorted(batch_dir.rglob(later_loop.LATER_RETRO_NUMBERS_FILE))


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
    folder = batch_dir / later_loop.LATER_RETRO_DIR
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / later_loop.LATER_RETRO_NUMBERS_LOG
    try:
        code = run_command(list(command), batch_dir, None, log)
    except OSError as err:
        return f"retro numbers command {command[0]!r} could not start: {err}"
    if code != 0:
        return f"retro numbers command exit {code}: {_log_tail(log)}"
    if not numbers_files(batch_dir):
        return "retro numbers command wrote no numbers file"
    return None


def run_retro(batch_dir: Path, command: Sequence[str], session: Callable[[str], str | None], run_command: CommandPort) -> str | None:
    """Retro of one batch: the numbers (command through run_command, only when no file exists), then one session when a file has a tripped signal and no causes file exists.

    session(prompt) runs the headless session and returns a reason on failure, None on success. -> None when nothing failed; otherwise the reason. Never raises."""
    try:
        reason = _ensure_numbers(batch_dir, command, run_command)
    except OSError as err:
        return f"retro numbers folder unreadable: {err}"
    if reason:
        return reason
    causes = batch_dir / later_loop.LATER_RETRO_DIR / later_loop.LATER_RETRO_CAUSES_FILE
    if causes.exists():
        return None
    try:
        files = numbers_files(batch_dir)
        tripped = any(has_signal(f) for f in files)
    except (OSError, UnicodeDecodeError) as err:
        return f"retro numbers unreadable: {err}"
    if not tripped:
        return None
    prompt = later_loop.LATER_RETRO_PROMPT.format(numbers=", ".join(str(f) for f in files), causes=causes)
    try:
        return session(prompt)
    except Exception as err:  # noqa: BLE001  # KEEP: the session boundary: any failure becomes a reason so the batch still ends
        return f"retro session failed: {err!r}"
