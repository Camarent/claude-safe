"""The blocked message of a final block: one message per block, sent by the process that runs the driver (see run_notice).

blocked_notifier is the notify port of fixer_launch and wave. A block with a question only the owner can answer (owner_question) is sent at once.
Any other block is tooling or environment, for the lead session: one terminal line, and a message only when no stuck reminder will follow.
The digest of the sent block is kept in the run-notice state file under BLOCKED_NOTICE_KEY.
"""

import hashlib
import logging
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from . import entry, fixer_hook
from .backlog_message import plain
from .configuration import (
    BACKLOG_MANUAL_BLOCK,
    BLOCKED_FILE,
    ENV_AGENT_SESSION,
    ENV_BACKLOG_BATCH,
    ENV_FIXER_CHILD,
    FIX_NEEDS_OWNER,
    LEAD_STEP_PREFIX,
    MANUAL_ROW_MARK,
    NO_FIX_ASK,
    WORK_DIR,
)
from .configuration.blocked_notice import (
    BLOCKED_NOTICE_BLOCK_LABEL,
    BLOCKED_NOTICE_DECISION_LABEL,
    BLOCKED_NOTICE_KEY,
    BLOCKED_NOTICE_NO_DECISION,
    BLOCKED_NOTICE_TITLE,
    BLOCKED_NOTICE_TOOLING,
)
from .run_notice import Sender, SenderFor, call_of, folder_of, notify_send, run_state_path
from .run_state import merge_state, state_of
from .supervise_ports import no_notify

logger = logging.getLogger(__name__)

OWNER_BLOCK_MARKS = (BACKLOG_MANUAL_BLOCK, LEAD_STEP_PREFIX, MANUAL_ROW_MARK, NO_FIX_ASK)  # a block line with one of these waits for a person


def never_reminded(folder: Path, stage: str) -> bool:
    """The harmless reminder check: no reminder follows, so every block is sent at once."""
    return False


def _block_lines(folder: str) -> list[str]:
    """-> the lines of the BLOCKED.md of FOLDER; [] when it cannot be read."""
    try:
        return Path(folder, BLOCKED_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def owner_question(folder: str) -> str:
    """-> what only the owner can answer in the block folder FOLDER, as one plain line; "" when the block is tooling or environment.

    The questions are the decision line of each needs-owner fix report, and each block line the driver marks as waiting for a person.
    """
    questions = [
        f"{report.ask}: {fixer_hook.read_decision(report.path) or BLOCKED_NOTICE_NO_DECISION.format(report=report.path)}"
        for report in fixer_hook.left_open(folder)
        if report.status == FIX_NEEDS_OWNER
    ]
    questions += [line for line in _block_lines(folder) if any(mark in line for mark in OWNER_BLOCK_MARKS)]
    return plain("; ".join(dict.fromkeys(questions)))


def blocked_text(run: str, folder: str, question: str) -> str:
    """The blocked message of the block folder FOLDER: title, RUN, first line of BLOCKED.md, then the owner's QUESTION or that none is open.
    Plain text: no code marks, no secrets."""
    first = next(iter(_block_lines(folder)), "")
    last = f"{BLOCKED_NOTICE_DECISION_LABEL}{question}" if question else BLOCKED_NOTICE_TOOLING
    return "\n".join([BLOCKED_NOTICE_TITLE, plain(run), BLOCKED_NOTICE_BLOCK_LABEL + plain(first), last])


def notice_digest(folder: str) -> str:
    """-> what one blocked message stands for: the block text of FOLDER and the owner's question, so a new question on the same text is sent."""
    digest = fixer_hook.block_digest(folder)
    question = owner_question(folder)
    return hashlib.sha256(f"{digest}{question}".encode()).hexdigest() if question else digest


def stored_blocked_digest(state_path: str) -> str | None:
    """-> the block digest the run-notice state file keeps under BLOCKED_NOTICE_KEY; None when it keeps none."""
    value = state_of(state_path).get(BLOCKED_NOTICE_KEY)
    return value if isinstance(value, str) else None


def blocked_notice(sender: Sender | None, state_path: str, folder: str, run: str, reminded: Callable[[], bool]) -> bool:
    """Send the blocked message of the block folder FOLDER of RUN once per block. -> True when sent.

    A block with no question for the owner is named on stderr, and is sent only when REMINDED says that no reminder follows. A question that
    could not be sent goes to stderr. Nothing is sent when the state file keeps the digest of this block. The digest is stored only after a
    sent message, and only when the state file exists (a run that sent its start has one): a stored digest also silences the reminder.
    """
    question = owner_question(folder)
    if not question:
        sys.stderr.write(BLOCKED_NOTICE_TOOLING + "\n")
    digest = notice_digest(folder)
    if stored_blocked_digest(state_path) == digest or (not question and reminded()):
        return False
    text = blocked_text(run, folder, question)
    sent = notify_send(sender, lambda: text)
    if sent and os.path.exists(state_path):
        merge_state(state_path, {BLOCKED_NOTICE_KEY: digest})
    if question and not sent:
        sys.stderr.write(text + "\n")
    return sent


def _reminder_follows(reminded: Callable[[Path, str], bool], work_dir: str, folder: str) -> bool:
    """-> the reminder check of the block folder FOLDER; a check that raises is logged and counts as no reminder, so the message goes out."""
    root = Path(work_dir)
    try:
        return reminded(root, Path(folder).relative_to(root / WORK_DIR).as_posix())
    except Exception:
        logger.exception("reminder check of %s failed", folder)
        return False


def blocked_notifier(
    args: list[str], environ: Mapping[str, str], send: SenderFor, reminded: Callable[[Path, str], bool] = never_reminded
) -> Callable[[], None]:
    """-> the notify port of the run ARGS: a call sends the blocked message of its feature folder (see blocked_notice) through the sender of its project.
    REMINDED(project folder, stage) says whether a stuck reminder follows if nobody fixes the block.

    The port is the no-op for a call that is not a run, for a batch (the loop sends its own), for a fixer child (its parent reports the block),
    and for a run an agent session started.
    """
    call = call_of(args)
    if call is None or environ.get(ENV_BACKLOG_BATCH) or environ.get(ENV_FIXER_CHILD) or environ.get(ENV_AGENT_SESSION):
        return no_notify
    name, work_dir = call
    sender = send(work_dir)
    state_path = run_state_path(work_dir, name)
    stage = folder_of(work_dir, entry.name_of_stage(name))

    def notify() -> None:
        folder = fixer_hook.blocked_dir(stage)
        run = f"{os.path.basename(os.path.abspath(work_dir))} / {name}"
        blocked_notice(sender, state_path, folder, run, lambda: _reminder_follows(reminded, work_dir, folder))

    return notify
