"""The blocked message of a final block: one message per block, sent by the process that runs the driver (see run_notice).

blocked_notifier is the notify port of fixer_launch and wave. A block with a question only the owner can answer (owner_question) is sent at once.
Any other block is tooling or environment, for the lead session: one terminal line, and the same message without a sound. It is never held
back for another job to send later: every block is delivered when it happens, and the stuck reminder is only a second call.
The time a question was sent is kept in the run-notice state file under BLOCKED_NOTICE_KEY: that block needs no reminder.
"""

import logging
import os
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from . import entry, fixer_hook, last_resort
from .backlog_message import plain
from .configuration import (
    BACKLOG_MANUAL_BLOCK,
    BLOCKED_FILE,
    ENV_AGENT_SESSION,
    ENV_BACKLOG_BATCH,
    ENV_FIXER_CHILD,
    LEAD_STEP_PREFIX,
    MANUAL_ROW_MARK,
    NO_FIX_ASK,
)
from .configuration.ask_causes import BLOCKED_NOTICE_CAUSE
from .configuration.blocked_notice import (
    BLOCKED_NOTICE_BLOCK_LABEL,
    BLOCKED_NOTICE_DECISION_LABEL,
    BLOCKED_NOTICE_KEY,
    BLOCKED_NOTICE_NO_DECISION,
    BLOCKED_NOTICE_TITLE,
    BLOCKED_NOTICE_TOOLING,
    BLOCKED_NOTICE_UNREADABLE,
    ROOT_CAUSE_LABEL,
)
from .fixer_report import report_question
from .run_notice import Sender, SenderFor, call_of, folder_of, notify_send, run_state_path
from .run_state import merge_state, state_of
from .supervise_ports import no_notify

logger = logging.getLogger(__name__)

OWNER_BLOCK_MARKS = (BACKLOG_MANUAL_BLOCK, LEAD_STEP_PREFIX, MANUAL_ROW_MARK, NO_FIX_ASK)  # a block line with one of these waits for a person


def _block_lines(folder: str) -> list[str]:
    """-> the lines of the BLOCKED.md of FOLDER; [] when it cannot be read."""
    try:
        return Path(folder, BLOCKED_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def owner_question(folder: str) -> str:
    """-> what only the owner can answer in the block folder FOLDER, as one plain line; "" when the block is tooling or environment.

    The questions are those of the current fix reports (report_question), and each block line the driver marks as waiting for a person.
    """
    questions = []
    for ask, path in fixer_hook.current_reports(folder):
        asked, decision = report_question(Path(path).read_text(encoding="utf-8", errors="replace"))
        if asked:
            questions.append(f"{ask}: {decision or BLOCKED_NOTICE_NO_DECISION.format(report=path)}")
    questions += [line for line in _block_lines(folder) if any(mark in line for mark in OWNER_BLOCK_MARKS)]
    return plain("; ".join(dict.fromkeys(questions)))


def lead_line(folder: str) -> str:
    """-> the last line of a block with no question for the owner: what the lead does about each ask no fixer session may take, else the tooling line."""
    lines = last_resort.lead_lines(folder, fixer_hook.read_open_asks(folder))
    return plain(BLOCKED_NOTICE_CAUSE.format(reasons="; ".join(lines.values()))) if lines else BLOCKED_NOTICE_TOOLING


def blocked_text(run: str, folder: str, question: str, root_causes: str = "") -> str:
    """The blocked message of the block folder FOLDER: title, RUN, first line of BLOCKED.md, the ROOT_CAUSES when a fixer named them,
    then the owner's QUESTION or that none is open.
    Plain text: no code marks, no secrets."""
    first = next(iter(_block_lines(folder)), "")
    last = f"{BLOCKED_NOTICE_DECISION_LABEL}{question}" if question else lead_line(folder)
    return "\n".join(
        [BLOCKED_NOTICE_TITLE, plain(run), BLOCKED_NOTICE_BLOCK_LABEL + plain(first), *([ROOT_CAUSE_LABEL + plain(root_causes)] if root_causes else []), last]
    )


def block_time(folder: str) -> float:
    """-> the time (epoch seconds) the BLOCKED.md of FOLDER was written; 0.0 when there is none."""
    try:
        return os.stat(os.path.join(folder, BLOCKED_FILE)).st_mtime
    except OSError:
        return 0.0


def question_sent(state_path: str, folder: str) -> bool:
    """-> True when the owner got the question of the block that stands in FOLDER now: a BLOCKED.md written after that message is another block."""
    sent_at = state_of(state_path).get(BLOCKED_NOTICE_KEY)
    return isinstance(sent_at, float) and block_time(folder) <= sent_at


def blocked_notice(send: Sender | None, quiet: Sender | None, state_path: str, folder: str, run: str) -> bool:
    """Send the blocked message of the block folder FOLDER of RUN: a question through SEND, any other block through QUIET. -> True when sent.

    Called once per final block of a run; a run that blocks again is told again. An unsent message goes to stderr. A sent question stores its
    time when the state file exists (a run that sent its start has one), so the reminder does not repeat it.
    """
    causes = ""
    try:
        question, causes = owner_question(folder), fixer_hook.root_causes(folder)
    except Exception:  # an unreadable report or log must not lose the block: it is sent as a question
        logger.exception("the question of %s cannot be read", folder)
        question = BLOCKED_NOTICE_UNREADABLE.format(folder=folder)
    text = blocked_text(run, folder, question, causes)
    sent = notify_send(send if question else quiet, lambda: text)
    if not question or not sent:
        sys.stderr.write((lead_line(folder) if sent else text) + "\n")
    if question and sent and os.path.exists(state_path):
        merge_state(state_path, {BLOCKED_NOTICE_KEY: time.time()})
    return sent


def blocked_notifier(args: list[str], environ: Mapping[str, str], send: SenderFor, quiet: SenderFor) -> Callable[[], None]:
    """-> the notify port of the run ARGS: a call sends the blocked message of its feature folder (see blocked_notice) through the senders of its project.
    SEND gives the sender of a question, QUIET the one that delivers without a sound.

    The port is the no-op for a call that is not a run, for a batch (the loop sends its own), for a fixer child (its parent reports the block),
    and for a run an agent session started.
    """
    call = call_of(args)
    if call is None or environ.get(ENV_BACKLOG_BATCH) or environ.get(ENV_FIXER_CHILD) or environ.get(ENV_AGENT_SESSION):
        return no_notify
    name, work_dir = call
    senders = send(work_dir), quiet(work_dir)
    state_path = run_state_path(work_dir, name)
    stage = folder_of(work_dir, entry.name_of_stage(name))

    def notify() -> None:
        folder = fixer_hook.blocked_dir(stage)
        run = f"{os.path.basename(os.path.abspath(work_dir))} / {name}"
        blocked_notice(*senders, state_path, folder, run)

    return notify
