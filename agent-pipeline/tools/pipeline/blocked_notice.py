"""The blocked message of a final block: one message per block text, sent by the process that runs the driver (see run_notice).

blocked_notifier is the notify port of fixer_launch and wave: a final block of a feature folder sends blocked_text once.
The digest of the sent block is kept in the run-notice state file under BLOCKED_NOTICE_KEY.
"""

import os
import sys
from collections.abc import Callable, Mapping, Sequence

from . import entry, fixer_hook
from .backlog_message import plain
from .configuration import BLOCKED_FILE, ENV_AGENT_SESSION, ENV_BACKLOG_BATCH, ENV_FIXER_CHILD, FIX_NEEDS_LEAD
from .configuration.blocked_notice import (
    BLOCKED_NOTICE_BLOCK_LABEL,
    BLOCKED_NOTICE_CAUSE_LABEL,
    BLOCKED_NOTICE_DECISION_LABEL,
    BLOCKED_NOTICE_KEY,
    BLOCKED_NOTICE_LEAD_CAUSES,
    BLOCKED_NOTICE_LEAD_LINE,
    BLOCKED_NOTICE_NO_ASK,
    BLOCKED_NOTICE_TITLE,
)
from .fixer_report import FixHeader, parse_header, report_decision
from .run_notice import Sender, SenderFor, call_of, folder_of, notify_send, run_state_path
from .run_state import merge_state, state_of
from .supervise_ports import no_notify
from .util import read_text


def blocked_text(folder: str, asks: Sequence[str]) -> str:
    """The blocked message of FOLDER: title, first line of BLOCKED.md, needs-lead reason per ask, and the open ASKS to decide.
    Plain text: no code marks, no secrets."""
    try:
        with open(os.path.join(folder, BLOCKED_FILE), encoding="utf-8") as fh:
            first = fh.readline()
    except OSError:
        first = ""
    lines = [BLOCKED_NOTICE_TITLE, BLOCKED_NOTICE_BLOCK_LABEL + plain(first)]
    for ask in asks:
        header = _header_of(fixer_hook.report_path(folder, ask))
        if header is not None and header.status == FIX_NEEDS_LEAD:
            lines.append(BLOCKED_NOTICE_CAUSE_LABEL + plain(header.cause))
    lines.append(BLOCKED_NOTICE_DECISION_LABEL + (plain(", ".join(asks)) or BLOCKED_NOTICE_NO_ASK))
    return "\n".join(lines)


def _lead_clears(folder: str, asks: Sequence[str]) -> str:
    """-> `<ask> (<cause>)` of each of ASKS when all of them are tooling or environment blocks: the fix report names such a cause and no decision.
    "" when the person must hear: no open ask, an ask with no valid report, another cause, or a decision to make."""
    named = []
    for ask in asks:
        text = read_text(fixer_hook.report_path(folder, ask))
        header = parse_header(text)
        if header is None or header.cause not in BLOCKED_NOTICE_LEAD_CAUSES or report_decision(text) is not None:
            return ""
        named.append(f"{ask} ({header.cause})")
    return ", ".join(named)


def _header_of(path: str) -> FixHeader | None:
    """The header of a fix report, or None when the file is missing, unreadable or has no valid header."""
    try:
        with open(path, encoding="utf-8") as fh:
            return parse_header(fh.read())
    except OSError:
        return None


def stored_blocked_digest(state_path: str) -> str | None:
    """-> the block digest the run-notice state file keeps under BLOCKED_NOTICE_KEY; None when it keeps none."""
    value = state_of(state_path).get(BLOCKED_NOTICE_KEY)
    return value if isinstance(value, str) else None


def blocked_notice(sender: Sender | None, state_path: str, stage: str) -> bool:
    """Send the blocked message of the feature folder STAGE once per block text. -> True when sent.

    Nothing is sent when the state file keeps the digest of the current BLOCKED.md of the stop. The digest is stored only after a sent message,
    and only when the state file exists (a run that sent its start has one). A block the lead session clears by itself (_lead_clears) is one stderr
    line for the lead and no message; its digest is not stored, so the stuck reminder still tells the person of a block that stays.
    """
    folder = fixer_hook.blocked_dir(stage)
    digest = fixer_hook.block_digest(folder)
    if stored_blocked_digest(state_path) == digest:
        return False
    asks = fixer_hook.read_open_asks(folder)
    if named := _lead_clears(folder, asks):
        print(BLOCKED_NOTICE_LEAD_LINE.format(asks=named), file=sys.stderr, flush=True)
        return False
    sent = notify_send(sender, lambda: blocked_text(folder, asks))
    if sent and os.path.exists(state_path):
        merge_state(state_path, {BLOCKED_NOTICE_KEY: digest})
    return sent


def blocked_notifier(args: list[str], environ: Mapping[str, str], send: SenderFor) -> Callable[[], None]:
    """-> the notify port of the run ARGS: a call sends the blocked message of its feature folder (see blocked_notice) through the sender of its project.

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
        blocked_notice(sender, state_path, stage)

    return notify
