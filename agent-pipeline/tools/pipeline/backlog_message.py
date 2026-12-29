"""The text of the backlog-loop notifications: the start, end and skip messages and the message of a run. Pure functions: the caller gathers the numbers and the sender sends the text. The cost helpers read the metrics files below a batch folder."""

import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .backlog_file import Entry
from .backlog_state import HistoryRow
from .configuration.backlog_loop import (
    BACKLOG_GIVE_UP_DECISION,
    BACKLOG_NOTHING_BUILT,
    BACKLOG_PHASE_GIVING_UP,
    BACKLOG_ROOT_CAUSE_UNKNOWN,
    BACKLOG_STEP_UNKNOWN,
    BACKLOG_TAIL_COMMAND,
)
from .configuration.layout import METRICS_LOG
from .fixer_metrics import read_runs
from .metrics import session_totals

CLOSED = "closed"
BLOCKED = "blocked"
LEFT = "left"
SHORT_TITLE_CHARS = 60  # the most characters of an entry problem shown as its short title, ellipsis included
ELLIPSIS = "..."  # the mark that ends a short title cut short
AREA_PREFIX_RE = re.compile(r"^[a-z][a-z0-9-]*:\s+")  # a leading area of an entry problem, such as `plan: ` or `code: `, left out of its title
FAILURE_CHARS = 200  # the most characters of a batch failure shown; the rest of a log is left out
REASON_CHARS = 200  # the most characters of an entry reason shown
SUMMARY_CHARS = 200  # the most characters of one run summary line shown
LEFT_OUT_RESERVE = 40  # characters kept free in a batch message for the line counting the body lines left out
LANDED_CHARS = 600  # the most characters of a batch's landed sentence with every title; more titles are counted only
STARTED = "started"  # the result word of a message about a run or batch that is under way
DONE_RESULTS = frozenset({"done", "synced", "planned"})  # result words that end well; any other result is blocked
EMOJI_STARTED = "🟡"  # state marks: at most one per line, and only on a title or an item line
EMOJI_DONE = "✅"
EMOJI_BLOCKED = "⛔"
EMOJI_NEW = "🆕"
SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")  # a whole sentence ends where this matches
ABBREVIATION_END_RE = re.compile(r"(?<![A-Za-z])(?:e\.g|i\.e|vs|cf|viz|etc)\.?$", re.IGNORECASE)  # a period that ends an abbreviation, not a sentence
CLAUSE_END_RE = re.compile(r"(?<=[,;:])\s+")  # a clause ends where this matches, when no sentence fits
ORIGIN_SEPARATOR = "@"  # an origin is `project@batch`, or the bare project when no batch filed it
REMOVED = "[removed]"
NO_REASON = "no reason recorded"
SEE_LOG = "see the batch log."  # shown for a failure or reason with no sentence or clause that fits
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
    step: str = BACKLOG_STEP_UNKNOWN  # the step that gave up: plan or driver; read only when the batch gave up
    root_cause: str = ""  # the text of the batch BLOCKED.md; its first line is the root cause of a give-up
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


def start_message(project: str, name: str, tasks: int, limit: int, log_path: str | None = None) -> str:
    """-> the text sent when a run starts: the header, the number of tasks and, with `log_path`, the tail command of the live log as the last line."""
    return fit([header(project, name, "started")], [], [f"Tasks: {tasks}", *_tail_line(log_path)], limit)


def batch_start_message(
    project: str, batch: str, ids: Sequence[str], titles: Sequence[str], pause_command: str, limit: int, log_path: str | None = None
) -> str:
    """-> the text sent when a loop batch starts: the header, one plain line per entry (its id and title), the number of entries, the pause command and, with `log_path`, the tail command of the live log as the last line."""
    body = [_item_line(f"- {plain(entry_id)}", plain(title)) for entry_id, title in zip(ids, titles, strict=True)]
    return fit(
        [header(project, f"batch {batch}", STARTED)],
        body,
        [f"Entries: {len(ids)}", f"Pause: {pause_command}", *_tail_line(log_path)],
        limit,
    )


def run_end_message(end: RunEnd, limit: int) -> str:
    """-> the text sent when a run ends: the header, one plain line per summary line, the duration and the cost."""
    body = [line for summary in end.summary if (line := _sentence(summary, SUMMARY_CHARS))]
    return fit([header(end.project, end.name, end.result)], body, [duration_line(end.seconds), cost_line(end.cost)], limit)


def skip_message(project: str, reason: str, open_count: int, pause_command: str, limit: int) -> str:
    """-> the text sent when a wake starts no batch: the header, the reason, the number of open entries and the pause command."""
    sentence = _sentence(_first_line(reason) or NO_REASON, REASON_CHARS) or SEE_LOG
    return fit(
        [header(project, "backlog loop", "skipped")],
        [f"Reason: {sentence}"],
        [f"Open entries: {open_count}", f"Pause: {pause_command}"],
        limit,
    )


def end_message(end: BatchEnd, limit: int) -> str:
    """-> the text sent when a batch ends: a prompt block when it gave up (see _give_up_message), else the result, the counts, one summary per entry, the filed entries, stale files, unparsed lines, the self-fed chain and the cost."""
    if end.result == BACKLOG_PHASE_GIVING_UP:
        return _give_up_message(end, limit)
    head = [header(end.project, f"batch {end.batch}", end.result), duration_line(end.seconds), cost_line(end.run_cost)]
    counts = _counts_line(end.outcomes)
    tail = [
        f"Self-fed: {end.self_fed}, chain cost ${end.chain_cost:.2f}",
        *_held_line(end.held),
        f"Pause: {end.pause_command}",
    ]
    room = limit - len("\n".join([*head, counts, *tail])) - len("\n") - LEFT_OUT_RESERVE
    body = [_landed_sentence(end.outcomes, min(LANDED_CHARS, room))]
    if end.failure is not None:
        body.append(f"Failure: {_sentence(_first_line(end.failure), FAILURE_CHARS) or SEE_LOG}")
    body.append(counts)
    for outcome in end.outcomes:
        body.extend(_outcome_lines(outcome))
    if end.filed:
        body.append("Filed by this batch:")
        body.extend(_item_line(f"- {EMOJI_NEW} {entry.id}", short_title(entry.problem)) for entry in end.filed)
    if end.stale:
        body.append("Stale files: " + ", ".join(end.stale))
    if end.unparsed:
        body.append(f"Unparsed lines: {end.unparsed}")
    return fit(head, body, tail, limit)


def _give_up_message(end: BatchEnd, limit: int) -> str:
    """-> the prompt block of a batch that gave up.

    Lines: header, repo, batch, step, root cause, the built phases, the counts, then the decision with its
    recommendation and the report path. No entry id is listed.
    """
    head = [header(end.project, f"batch {end.batch}", end.result)]
    body = [
        f"Repo: {plain(end.project)}",
        f"Batch: {plain(end.batch)}",
        f"Step: {end.step}",
        f"Root cause: {_sentence(_first_line(end.root_cause), FAILURE_CHARS) or BACKLOG_ROOT_CAUSE_UNKNOWN}",
        *([f"Failure: {_sentence(_first_line(end.failure), FAILURE_CHARS) or SEE_LOG}"] if end.failure is not None else []),
        f"Built: {_built_text(end.built)}",
        _counts_line(end.outcomes),
    ]
    tail = [*_held_line(end.held), BACKLOG_GIVE_UP_DECISION, f"Report: {plain(end.report)}"]
    return fit(head, body, tail, limit)


def _held_line(held: Sequence[str]) -> list[str]:
    """-> the line naming the later features a blocked feature holds back, as a list; [] when none is held."""
    return [f"Held back: {', '.join(plain(entry_id) for entry_id in held)}"] if held else []


def _built_text(built: Sequence[tuple[str, int]]) -> str:
    """-> each built phase with its landed task count, joined by `; `; the nothing-built text when no phase is done."""
    return "; ".join(f"{plain(name)} ({count} landed)" for name, count in built) or BACKLOG_NOTHING_BUILT


def _landed_sentence(outcomes: Sequence[Outcome], chars: int) -> str:
    """-> one sentence naming every landed task title in full when it fits chars, else a count-only sentence; or saying that none landed."""
    titles = [plain(title).rstrip(".") for outcome in outcomes for title in outcome.landed]
    if not titles:
        return "No task landed."
    noun = "task" if len(titles) == 1 else "tasks"
    full = f"Landed {len(titles)} {noun}: {'; '.join(titles)}."
    return full if len(full) <= chars else f"Landed {len(titles)} {noun}."


def short_title(problem: str) -> str:
    """-> the title of an entry problem: its first line, plain, without a leading area prefix (`plan: `), as its first whole sentence; a sentence longer than SHORT_TITLE_CHARS is cut at a word boundary and ends with ELLIPSIS. "" only when the problem has no text."""
    raw = _first_sentence(AREA_PREFIX_RE.sub("", _first_line(problem), count=1))
    sentence = raw.rstrip(",;:") or raw  # punctuation only: keep it, so the title is never empty
    if len(sentence) <= SHORT_TITLE_CHARS:
        return sentence
    return _cut_at_word(sentence, SHORT_TITLE_CHARS)


def _cut_at_word(text: str, chars: int) -> str:
    """-> text cut to at most chars characters, ending with ELLIPSIS, at its last space before the cut; a single word longer than that is cut inside it."""
    room = chars - len(ELLIPSIS)
    head = text[: room + 1]
    space = head.rfind(" ")
    cut = head[:space] if space > 0 else text[:room]
    return cut.rstrip(",;:") + ELLIPSIS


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


def _first_fitting(text: str, chars: int) -> str:
    """-> the first whole sentence of text; when it is longer than chars, its first whole clause; "" when neither fits. Never cut inside a word or sentence."""
    sentence = _first_sentence(text)
    if len(sentence) <= chars:
        return sentence
    clause = CLAUSE_END_RE.split(sentence, maxsplit=1)[0]
    return clause if len(clause) <= chars else ""


def _brief(text: str, chars: int) -> str:
    """-> the first whole sentence of text (see _first_fitting), then each following whole sentence that still fits chars; "" when none fits. Never cut inside a word or sentence."""
    sentence = _first_sentence(text)
    kept = _first_fitting(text, chars)
    if kept != sentence:
        return kept
    rest = text[len(sentence) :].lstrip()
    while rest:
        following = _first_sentence(rest)
        if len(kept) + 1 + len(following) > chars:
            break
        kept = f"{kept} {following}"
        rest = rest[len(following) :].lstrip()
    return kept


def _sentence(text: str, chars: int) -> str:
    """-> the first whole sentence or clause of the plain text (see _brief), ending with a period; "" when none fits chars."""
    body = _brief(plain(text), chars).rstrip(",;:")
    if not body:
        return ""
    return body if body.endswith((".", "!", "?")) else body + "."


def _counts_line(outcomes: Sequence[Outcome]) -> str:
    counts = {status: sum(1 for o in outcomes if o.status == status) for status in (CLOSED, BLOCKED, LEFT)}
    return f"Closed: {counts[CLOSED]}, blocked: {counts[BLOCKED]}, left open: {counts[LEFT]}"


def _outcome_lines(outcome: Outcome) -> list[str]:
    entry = outcome.entry
    if outcome.status == CLOSED:
        landed = "; ".join(plain(title) for title in outcome.landed) if outcome.landed else "no task title recorded"
        return [_item_line(f"{EMOJI_DONE} Closed {entry.id}", short_title(entry.problem)), f"Landed: {landed}."]
    why_line = f"Why: {_sentence(_first_line(outcome.reason) or NO_REASON, REASON_CHARS) or SEE_LOG}"
    if outcome.status == BLOCKED:
        return [_item_line(f"{EMOJI_BLOCKED} Blocked {entry.id}", short_title(entry.problem)), why_line]
    return [_item_line(f"Left {entry.id}", short_title(entry.problem)), why_line]
