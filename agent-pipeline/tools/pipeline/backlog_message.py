"""The text of the backlog-loop notifications: the start, end and skip messages and the message of a run. Pure functions: the caller gathers the numbers and the sender sends the text. The cost helpers read the metrics files below a batch folder."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .backlog_file import Entry
from .backlog_state import HistoryRow
from .configuration.layout import METRICS_LOG
from .fixer_metrics import read_runs
from .metrics import session_totals

CLOSED = "closed"
BLOCKED = "blocked"
LEFT = "left"
SHORT_TITLE_CHARS = 60  # the most characters of an entry problem shown as its short title
FAILURE_CHARS = 200  # the most characters of a batch failure shown; the rest of a log is left out
REASON_CHARS = 200  # the most characters of an entry reason shown
PROBLEM_CHARS = 400  # the most characters of an entry problem shown in a closed summary
SUMMARY_CHARS = 200  # the most characters of one run summary line shown
ELLIPSIS = "..."
ORIGIN_SEPARATOR = "@"  # an origin is `project@batch`, or the bare project when no batch filed it
REMOVED = "[removed]"
NO_REASON = "no reason recorded"
TRACEBACK_HEADER = "Traceback (most recent call last):"
SECRET_PATTERNS = (  # what never reaches a message: URLs, bot tokens, bearer values, named secrets and long opaque keys
    re.compile(r"\b[a-z][a-z0-9+.-]{0,31}://[^\s'\"<>]*[^\s'\"<>.,;:)]", re.IGNORECASE),
    re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{30,}"),
    re.compile(r"(?<=\bbearer )[A-Za-z0-9._~+/=-]+", re.IGNORECASE),
    re.compile(r"\bauthorization:\s*basic\s+[A-Za-z0-9+/=._~-]+", re.IGNORECASE),
    re.compile(r"(?:token|password|secret|key)\"?\s*[:=]\s*\"?[^\s,;\"}]+", re.IGNORECASE),
    re.compile(r"(?<![A-Za-z0-9_-])(?:sk|gh[pousr]|glpat|github_pat|xox[abp])[-_][A-Za-z0-9_-]{16,}"),
    re.compile(r"(?<![A-Za-z0-9_-])AKIA[0-9A-Z]{16}(?![A-Za-z0-9_-])"),  # AWS access key id
    re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35}"),  # Google API key
)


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
    """-> the previous self-fed value plus one when every origin is this project at a batch in history; otherwise 0. No origins gives 0."""
    if not origins:
        return 0
    batches = {row.batch for row in history}
    if not all(_is_loop_origin(origin, project, batches) for origin in origins):
        return 0
    return (history[-1].self_fed if history else 0) + 1


def _is_loop_origin(origin: str, project: str, batches: set[str]) -> bool:
    """-> True when origin is `project@batch` with this project and a batch in batches. A bare project has no batch, so it is False."""
    name, separator, batch = origin.rpartition(ORIGIN_SEPARATOR)
    return bool(separator) and name == project and batch in batches


def chain_cost(cost: float, history: Sequence[HistoryRow], self_fed_value: int) -> float:
    """-> the USD of the chain that ends with this batch: its cost plus the cost of the last self_fed_value history rows. Value N means the batch and the last N history rows form one chain."""
    rows = history[max(0, len(history) - self_fed_value) :]
    return cost + sum(row.cost for row in rows)


def fit(head: Sequence[str], body: Sequence[str], tail: Sequence[str], limit: int) -> str:
    """-> the lines head, the leading body lines that fit, a line counting the body lines left out, then tail. A line is never cut. Head and tail are always kept, so they must fit alone."""
    for kept in range(len(body), -1, -1):
        left = len(body) - kept
        notice = [f"... {left} more lines left out"] if left else []
        text = "\n".join([*head, *body[:kept], *notice, *tail])
        if len(text) <= limit:
            return text
    raise ValueError(f"the head and tail of the message are longer than {limit} characters")


def header(project: str, name: str, result: str) -> str:
    """-> the first line of every loop notification: the project, the name, a colon and the result."""
    return f"{plain(project)} {plain(name)}: {plain(result)}"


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


def start_message(project: str, name: str, tasks: int, limit: int) -> str:
    """-> the text sent when a run starts: the header and the number of tasks."""
    return fit([header(project, name, "started")], [], [f"Tasks: {tasks}"], limit)


def batch_start_message(project: str, batch: str, ids: Sequence[str], titles: Sequence[str], pause_command: str, limit: int) -> str:
    """-> the text sent when a loop batch starts: the header, one plain line per entry (its id and title), the number of entries and the pause command."""
    body = [f"- {plain(entry_id)}: {plain(title)}" for entry_id, title in zip(ids, titles, strict=True)]
    return fit(
        [header(project, f"Later batch {batch}", "started")],
        body,
        [f"Entries: {len(ids)}", f"Pause: {pause_command}"],
        limit,
    )


def run_end_message(end: RunEnd, limit: int) -> str:
    """-> the text sent when a run ends: the header, one plain line per summary line, the duration and the cost."""
    body = [_cut(plain(line), SUMMARY_CHARS) for line in end.summary]
    return fit([header(end.project, end.name, end.result)], body, [duration_line(end.seconds), cost_line(end.cost)], limit)


def skip_message(project: str, reason: str, open_count: int, pause_command: str, limit: int) -> str:
    """-> the text sent when a wake starts no batch: the header, the reason, the number of open entries and the pause command."""
    return fit(
        [header(project, "backlog loop", "skipped")],
        [f"Reason: {_cut(_first_line(reason) or NO_REASON, REASON_CHARS)}"],
        [f"Open entries: {open_count}", f"Pause: {pause_command}"],
        limit,
    )


def end_message(end: BatchEnd, limit: int) -> str:
    """-> the text sent when a batch ends: the result, the counts, one summary per entry, the filed entries, stale files, unparsed lines, the self-fed chain and the cost."""
    head = [header(end.project, f"Later batch {end.batch}", end.result), duration_line(end.seconds)]
    body = [] if end.failure is None else [f"Failure: {_cut(_first_line(end.failure), FAILURE_CHARS)}"]
    body.append(_counts_line(end.outcomes))
    for outcome in end.outcomes:
        body.extend(_outcome_lines(outcome))
    if end.filed:
        body.append("Filed by this batch:")
        body.extend(f"- {entry.id}: {short_title(entry.problem)}" for entry in end.filed)
    if end.stale:
        body.append("Stale files: " + ", ".join(end.stale))
    if end.unparsed:
        body.append(f"Unparsed lines: {end.unparsed}")
    held = [f"Held back: {', '.join(plain(entry_id) for entry_id in end.held)}"] if end.held else []
    tail = [
        f"Self-fed: {end.self_fed}, chain cost ${end.chain_cost:.2f}",
        cost_line(end.run_cost),
        *held,
        f"Pause: {end.pause_command}",
    ]
    return fit(head, body, tail, limit)


def short_title(problem: str) -> str:
    """-> the first line of an entry problem, plain, cut to SHORT_TITLE_CHARS with an ellipsis."""
    return _cut(_first_line(problem), SHORT_TITLE_CHARS)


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


def _cut(text: str, chars: int) -> str:
    """-> text when it fits chars, else its first chars - len(ELLIPSIS) characters and the ellipsis."""
    return text if len(text) <= chars else text[: chars - len(ELLIPSIS)] + ELLIPSIS


def _sentence(text: str, chars: int) -> str:
    """-> the plain text cut to chars, ending with a period unless it already ends with one."""
    body = _cut(plain(text), chars)
    return body if body.endswith(".") else body + "."


def _counts_line(outcomes: Sequence[Outcome]) -> str:
    counts = {status: sum(1 for o in outcomes if o.status == status) for status in (CLOSED, BLOCKED, LEFT)}
    return f"Closed: {counts[CLOSED]}, blocked: {counts[BLOCKED]}, left open: {counts[LEFT]}"


def _outcome_lines(outcome: Outcome) -> list[str]:
    entry = outcome.entry
    if outcome.status == CLOSED:
        landed = "; ".join(plain(title) for title in outcome.landed) if outcome.landed else "no task title recorded"
        return [f"Closed {entry.id}: {short_title(entry.problem)}", f"{_sentence(entry.problem, PROBLEM_CHARS)} Landed: {landed}."]
    label = "Blocked" if outcome.status == BLOCKED else "Left"
    return [f"{label} {entry.id}: {short_title(entry.problem)}", f"Why: {_sentence(_first_line(outcome.reason) or NO_REASON, REASON_CHARS)}"]
