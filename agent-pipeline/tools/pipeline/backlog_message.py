"""The text of the backlog-loop notifications: the start, end and skip messages and the message of a run. Pure functions: the caller gathers the numbers and the sender sends the text. The cost helpers read the metrics files below a batch folder."""

import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .backlog_file import Entry
from .backlog_state import HistoryRow
from .configuration.backlog import BACKLOG_OTHER_LOOP, BACKLOG_OTHER_ORIGIN
from .configuration.backlog_loop import (
    BACKLOG_GIVE_UP_DECISION,
    BACKLOG_NOTHING_BUILT,
    BACKLOG_PHASE_GIVING_UP,
    BACKLOG_ROOT_CAUSE_UNKNOWN,
    BACKLOG_STEP_UNKNOWN,
    BACKLOG_TAIL_COMMAND,
)
from .configuration.blocked_notice import BLOCKED_NOTICE_DECISION_LABEL, ROOT_CAUSE_LABEL
from .configuration.layout import METRICS_LOG
from .fixer_metrics import read_runs
from .metrics import session_totals
from .verdicts import TRACEBACK_HEADER

CLOSED = "closed"
BLOCKED = "blocked"
LEFT = "left"
AREA_PREFIX_RE = re.compile(r"^[a-z][a-z0-9-]*:\s+")  # a leading area of an entry problem, such as `plan: ` or `code: `, left out of its title
FAILURE_CHARS = 600  # the most characters of a batch failure shown, in whole sentences; a longer first sentence is a log line: SEE_LOG names the log
REASON_CHARS = 600  # the same for an entry reason
SUMMARY_CHARS = 600  # the same for one run summary line
STARTED = "started"  # the result word of a message about a run or batch that is under way
DONE_RESULTS = frozenset({"done", "synced", "planned"})  # result words that end well; any other result is blocked
EMOJI_STARTED = "🟡"  # state marks: one per state, only on the title of a message or of a group of entries
EMOJI_DONE = "🏁"  # a run or batch that ended well
EMOJI_BLOCKED = "⛔"
EMOJI_CLOSED = "✅"
EMOJI_LEFT = "⏳"
EMOJI_NEW = "🆕"
SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")  # a whole sentence ends where this matches
ABBREVIATION_END_RE = re.compile(r"(?<![A-Za-z])(?:e\.g|i\.e|vs|cf|viz|etc)\.?$", re.IGNORECASE)  # a period that ends an abbreviation, not a sentence
ORIGIN_SEPARATOR = "@"  # an origin is `project@batch`, or the bare project when no batch filed it
REMOVED = "[removed]"
NO_REASON = "no reason recorded"
SEE_LOG = "see the batch log."  # shown for a failure or reason with no sentence that fits
URL_RE = re.compile(r"\b[a-z][a-z0-9+.-]{0,31}://[^\s'\"<>]*[^\s'\"<>.,;:)]", re.IGNORECASE)
CREDENTIAL_PATTERNS = (  # bot tokens, bearer values, named secrets and long opaque keys
    re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{30,}"),
    re.compile(r"(?<=\bbearer )[A-Za-z0-9._~+/=-]+", re.IGNORECASE),
    re.compile(r"\bauthorization:\s*basic\s+[A-Za-z0-9+/=._~-]+", re.IGNORECASE),
    re.compile(r"(?:token|password|secret|key)\"?\s*[:=]\s*\"?[^\s,;\"}]+", re.IGNORECASE),
    re.compile(r"(?<![A-Za-z0-9_-])(?:sk|gh[pousr]|glpat|github_pat|xox[abp])[-_][A-Za-z0-9_-]{16,}"),
    re.compile(r"(?<![A-Za-z0-9_-])AKIA[0-9A-Z]{16}(?![A-Za-z0-9_-])"),  # AWS access key id
    re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35}"),  # Google API key
)
SECRET_PATTERNS = (URL_RE, *CREDENTIAL_PATTERNS)  # what never reaches a message


@dataclass(frozen=True, slots=True)
class Outcome:
    """One entry of the batch. `status` is CLOSED, BLOCKED or LEFT; `reason` says why an entry is not closed; `landed` holds the titles of the tasks that landed for it."""

    entry: Entry
    status: str
    reason: str
    landed: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BatchEnd:
    """What the end message reports. `filed` holds the entries whose origin names this batch; `run_cost` is the list-price estimate of the batch; `seconds` is its duration; `held` holds the ids of the later features that a blocked feature holds back."""

    batch: str
    project: str
    seconds: float
    result: str
    failure: str | None
    outcomes: tuple[Outcome, ...]
    filed: tuple[Entry, ...]
    self_fed: int
    chain_cost: float
    run_cost: float
    stale: tuple[str, ...]
    unparsed: int
    pause_command: str
    held: tuple[str, ...] = ()
    step: str = BACKLOG_STEP_UNKNOWN  # the step that gave up: plan or driver; read only when the batch gave up
    question: str = ""  # what only the owner can answer (blocked_notice.owner_question): a give-up asks this, not the general decision
    root_cause: str = ""  # the text of the batch BLOCKED.md; its first line is the root cause of a give-up
    root_cause_state: str = ""  # what became of the root cause of each open ask (fixer_hook.root_causes): fixed, or the task that was filed
    built: tuple[tuple[str, int], ...] = ()  # the done phases of a give-up batch: (phase folder name, landed task count)
    report: str = ""  # the path of the report a give-up points the owner to


@dataclass(frozen=True, slots=True)
class RunEnd:
    """What the end message of a run reports: its project and name, its result, its duration in seconds, its list-price cost in USD and its summary lines (text from a file)."""

    project: str
    name: str
    result: str
    seconds: float
    cost: float
    summary: tuple[str, ...]


def batch_cost(batch_dir: Path) -> float:
    """-> the USD of the session rows and fixer run rows of every metrics file below batch_dir. A missing file or a row without a cost counts as 0."""
    total = 0.0
    for path in sorted(batch_dir.rglob(METRICS_LOG)):
        total += session_totals(path)[1]
        total += sum(run.get("cost_usd") or 0 for run in read_runs(path.parent))
    return total


def self_fed(project: str, origins: Sequence[str], history: Sequence[HistoryRow]) -> int:
    """-> the previous self-fed value plus one when every origin is a loop (_is_loop_origin); otherwise 0. No origins gives 0."""
    if not origins:
        return 0
    batches = {row.batch for row in history}
    if not all(_is_loop_origin(origin, project, batches) for origin in origins):
        return 0
    return (history[-1].self_fed if history else 0) + 1


def _is_loop_origin(origin: str, project: str, batches: set[str]) -> bool:
    """-> True when origin is `project@batch` with this project and a batch in batches, or the loop of another project.
    A bare project has no batch, so it is False."""
    if origin == f"{BACKLOG_OTHER_ORIGIN}{ORIGIN_SEPARATOR}{BACKLOG_OTHER_LOOP}":
        return True
    name, separator, batch = origin.rpartition(ORIGIN_SEPARATOR)
    return bool(separator) and name == project and batch in batches


def chain_cost(cost: float, history: Sequence[HistoryRow], self_fed_value: int) -> float:
    """-> the USD of the chain that ends with this batch: its cost plus the cost of the last self_fed_value history rows. Value N means the batch and the last N history rows form one chain."""
    rows = history[max(0, len(history) - self_fed_value) :]
    return cost + sum(row.cost for row in rows)


def message(*blocks: Sequence[str]) -> str:
    """-> the text of a notification: each block is its lines, a blank line stands between two blocks, an empty block is left out. The text has no
    length limit: the send splits it (message_split)."""
    return "\n\n".join("\n".join(block) for block in blocks if block)


def header(project: str, name: str, result: str) -> str:
    """-> the title line of every loop notification: the state mark of the result, the project, the name, a colon and the result."""
    return f"{_state_emoji(result)} {plain(project)} {plain(name)}: {plain(result)}"


def _state_emoji(result: str) -> str:
    """-> the mark of a result: started, done (finished) or blocked (anything else, a failure or a skip)."""
    if result == STARTED:
        return EMOJI_STARTED
    return EMOJI_DONE if result in DONE_RESULTS else EMOJI_BLOCKED


def duration_line(seconds: float) -> str:
    """-> the duration as hours and minutes, or minutes, or whole seconds below one minute."""
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"Duration: {hours}h {minutes}m"
    if minutes:
        return f"Duration: {minutes}m"
    return f"Duration: {secs}s"


def cost_line(cost: float) -> str:
    """-> the list-price cost of a batch or run in USD, marked as an estimate."""
    return f"Run cost ${cost:.2f} (list-price estimate)"


def _tail_line(log_path: str | None) -> list[str]:
    """-> the line that follows the live log at `log_path` with `tail -f`, quoted for a shell; [] when there is no log path. Not plain: the path reaches the message as it is."""
    return [] if log_path is None else [f"{BACKLOG_TAIL_COMMAND} {shlex.quote(log_path)}"]


def start_message(project: str, name: str, tasks: int, log_path: str | None = None) -> str:
    """-> the text sent when a run starts: the header, the number of tasks and, with `log_path`, the tail command of the live log as the last line."""
    return message([header(project, name, STARTED), f"Tasks: {tasks}", *_tail_line(log_path)])


def batch_start_message(project: str, batch: str, ids: Sequence[str], titles: Sequence[str], pause_command: str, log_path: str | None = None) -> str:
    """-> the text sent when a loop batch starts: the header and the number of entries, one block per entry (its id and title), the pause command and, with `log_path`, the tail command of the live log as the last line."""
    return message(
        [header(project, f"batch {batch}", STARTED), f"Entries: {len(ids)}"],
        *([_item_line(plain(entry_id), plain(title))] for entry_id, title in zip(ids, titles, strict=True)),
        [f"Pause: {pause_command}", *_tail_line(log_path)],
    )


def run_end_message(end: RunEnd) -> str:
    """-> the text sent when a run ends: the header, one plain line per summary line, the duration and the cost."""
    body = [_sentence(summary, SUMMARY_CHARS) or SEE_LOG for summary in end.summary if summary.strip()]
    return message([header(end.project, end.name, end.result)], body, [duration_line(end.seconds), cost_line(end.cost)])


def skip_message(project: str, reason: str, open_count: int, pause_command: str) -> str:
    """-> the text sent when a wake starts no batch: the header, the reason, the number of open entries and the pause command."""
    sentence = _sentence(_first_line(reason) or NO_REASON, REASON_CHARS) or SEE_LOG
    return message([header(project, "backlog loop", "skipped"), f"Reason: {sentence}"], [f"Open entries: {open_count}", f"Pause: {pause_command}"])


def end_message(end: BatchEnd) -> str:
    """-> the text sent when a batch ends: a prompt block when it gave up (see _give_up_message), else the result, the duration, the cost and the counts, the failure, the entries grouped by state with one block per entry, the filed entries, then stale files, unparsed lines, the self-fed chain and the pause command."""
    if end.result == BACKLOG_PHASE_GIVING_UP:
        return _give_up_message(end)
    head = [
        header(end.project, f"batch {end.batch}", end.result),
        duration_line(end.seconds),
        cost_line(end.run_cost),
        _counts_line(end.outcomes),
        _landed_line(end.outcomes),
    ]
    return message(
        head,
        _failure_lines(end.failure),
        *_outcome_blocks(end.outcomes),
        *_group(f"{EMOJI_NEW} Filed by this batch", [[_item_line(entry.id, short_title(entry.problem))] for entry in end.filed]),
        [
            *(["Stale files: " + ", ".join(end.stale)] if end.stale else []),
            *([f"Unparsed lines: {end.unparsed}"] if end.unparsed else []),
            f"Self-fed: {end.self_fed}, chain cost ${end.chain_cost:.2f}",
            *_held_line(end.held),
            f"Pause: {end.pause_command}",
        ],
    )


def _give_up_message(end: BatchEnd) -> str:
    """-> the prompt block of a batch that gave up.

    Lines: header, repo, batch, step, root cause, the built phases, the counts, then the decision with its
    recommendation and the report path. No entry id is listed.
    """
    return message(
        [header(end.project, f"batch {end.batch}", end.result), f"Repo: {plain(end.project)}", f"Batch: {plain(end.batch)}", f"Step: {end.step}"],
        [
            f"Root cause: {_sentence(_first_line(end.root_cause), FAILURE_CHARS) or BACKLOG_ROOT_CAUSE_UNKNOWN}",
            *([f"{ROOT_CAUSE_LABEL}{plain(end.root_cause_state)}"] if end.root_cause_state else []),
            *_failure_lines(end.failure),
            f"Built: {_built_text(end.built)}",
            _counts_line(end.outcomes),
        ],
        [*_held_line(end.held), f"{BLOCKED_NOTICE_DECISION_LABEL}{end.question}" if end.question else BACKLOG_GIVE_UP_DECISION, f"Report: {plain(end.report)}"],
    )


def _failure_lines(failure: str | None) -> list[str]:
    """-> the line of a batch failure, as a list; [] when there is none."""
    return [] if failure is None else [f"Failure: {_sentence(_first_line(failure), FAILURE_CHARS) or SEE_LOG}"]


def _held_line(held: Sequence[str]) -> list[str]:
    """-> the line naming the later features a blocked feature holds back, as a list; [] when none is held."""
    return [f"Held back: {', '.join(plain(entry_id) for entry_id in held)}"] if held else []


def _built_text(built: Sequence[tuple[str, int]]) -> str:
    """-> each built phase with its landed task count, joined by `; `; the nothing-built text when no phase is done."""
    return "; ".join(f"{plain(name)} ({count} landed)" for name, count in built) or BACKLOG_NOTHING_BUILT


def _landed_line(outcomes: Sequence[Outcome]) -> str:
    """-> how many tasks landed; their titles stand in the block of their entry."""
    count = sum(len(outcome.landed) for outcome in outcomes)
    return f"Landed: {count} {'task' if count == 1 else 'tasks'}"


def short_title(problem: str) -> str:
    """-> the title of an entry problem: its first line, plain, without a leading area prefix (`plan: `), as its first whole sentence, never cut. "" only when the problem has no text."""
    raw = _first_sentence(AREA_PREFIX_RE.sub("", _first_line(problem), count=1))
    return raw.rstrip(",;:") or raw  # punctuation only: keep it, so the title is never empty


def _item_line(label: str, title: str) -> str:
    """-> the line of one entry: its label and title, or the label alone when the title is empty."""
    return f"{label}: {title}" if title else label


def plain(text: str) -> str:
    """-> the text with secrets replaced and code marks and line breaks removed, so a summary carries no code or secret."""
    text = text.replace("`", "")
    for pattern in SECRET_PATTERNS:
        text = pattern.sub(REMOVED, text)
    return " ".join(text.split())


def _first_line(text: str) -> str:
    """-> the first non-blank line of text, plain; for a traceback the last one, which names the error. Other lines of a log never reach a message."""
    lines = text.strip().split("\n")
    return plain(lines[-1] if lines[0].startswith(TRACEBACK_HEADER) else lines[0])


def _first_sentence(text: str) -> str:
    """-> the text up to its first whole sentence end; the period of a common abbreviation does not end a sentence."""
    for match in SENTENCE_END_RE.finditer(text):
        head = text[: match.start()]
        if ABBREVIATION_END_RE.search(head):
            continue
        return head
    return text


def _brief(text: str, chars: int) -> str:
    """-> the first whole sentence of text, then each following whole sentence that still fits chars; "" when the first does not fit. Never cut inside a sentence."""
    kept = _first_sentence(text)
    if len(kept) > chars:
        return ""
    rest = text[len(kept) :].lstrip()
    while rest:
        following = _first_sentence(rest)
        if len(kept) + 1 + len(following) > chars:
            break
        kept = f"{kept} {following}"
        rest = rest[len(following) :].lstrip()
    return kept


def _sentence(text: str, chars: int) -> str:
    """-> the first whole sentences of the plain text (see _brief), ending with a period; "" when none fits chars."""
    body = _brief(plain(text), chars).rstrip(",;:")
    if not body:
        return ""
    return body if body.endswith((".", "!", "?")) else body + "."


def _counts_line(outcomes: Sequence[Outcome]) -> str:
    counts = {status: sum(1 for o in outcomes if o.status == status) for status in (CLOSED, BLOCKED, LEFT)}
    return f"Closed: {counts[CLOSED]}, blocked: {counts[BLOCKED]}, left open: {counts[LEFT]}"


def _outcome_blocks(outcomes: Sequence[Outcome]) -> list[list[str]]:
    """-> the entries grouped by state: closed, blocked, left open."""
    blocks = []
    for status, title in ((CLOSED, f"{EMOJI_CLOSED} Closed"), (BLOCKED, f"{EMOJI_BLOCKED} Blocked"), (LEFT, f"{EMOJI_LEFT} Left open")):
        blocks += _group(title, [_outcome_lines(outcome) for outcome in outcomes if outcome.status == status])
    return blocks


def _group(title: str, blocks: list[list[str]]) -> list[list[str]]:
    """-> TITLE as a block of its own, then BLOCKS; [] when there is no block."""
    return [[title], *blocks] if blocks else []


def _outcome_lines(outcome: Outcome) -> list[str]:
    """-> the block of one entry: its id and title, then the tasks that landed for it, or why it is not closed."""
    title = _item_line(outcome.entry.id, short_title(outcome.entry.problem))
    if outcome.status == CLOSED:
        return [title, *([f"- {plain(task)}" for task in outcome.landed] or ["No task title recorded."])]
    return [title, f"Why: {_sentence(_first_line(outcome.reason) or NO_REASON, REASON_CHARS) or SEE_LOG}"]
