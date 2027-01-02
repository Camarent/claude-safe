"""Tool calls that gave a session nothing, per role (a section of cs-numbers): refused ones, failed ones and ones whose output was cut.

Refused: a hook, a permission rule or the classifier stopped the call. Failed: the call itself was wrong (a missing path, an edit that matches nothing, a bad
option, rejected input). A red test or check is a result and counts as neither. Cut: the output was shortened or saved to a file.
The transcripts hold all three with their cost. For a role without a transcript the guard log of the stage gives the refusals of our own hooks."""

import collections
import os
import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import Any, Protocol

import denial_log
from pipeline import prices
from pipeline.configuration import CLAUDE_PROVIDER, EV_FIXER_RUN, SCRATCH_DIR, SESS_DENIAL_COUNT, SESS_VIBE_REFUSED
from pipeline.session_totals import USAGE_KEYS

from retro.denials import blocks, read_events, result_text

REFUSED, FAILED, CUT = "refused", "failed", "cut"
OUTCOMES = (REFUSED, FAILED, CUT)
TOP_KINDS = 3
HEAD_CHARS = 400  # a fault names itself at the start of the result; later text may quote one
FIXER = "fixer"
RAN = "Exit code"  # the start of the result of a command that ran: no hook and no permission rule stopped it
RESULT_OF_A_CHECK = re.compile(r"FAIL exit \d")  # the line of qrun: the command ran and was red

KINDS = {  # outcome -> (kind, pattern of the start of the result), the first match counts
    REFUSED: (
        ("qrun alone", r"one qrun per Bash call|No pipe"),
        ("cd before git", r"instead of `cd |before running a version-control"),
        ("main checkout write", r"Edit the job worktree, not the main checkout"),
        ("report-only write", r"may write only the input of its own report"),
        ("tests outside the worktree", r"Run tests in the job worktree"),
        ("sed form", r"`sed -n` is allowed|sed command"),
        ("queue tool", r"cs-backlog|backlog\.md loop"),
        ("variable before a command", r"no variable assignment|variable prefix|env prefix"),
        ("reviewer guard", r"Reviewer sessions may|review_guard"),
        ("other hook", r"hook error"),
        ("several parts need approval", r"multiple operations"),
        ("cannot be checked", r"can't be checked|cannot be checked|could not be parsed|too complex"),
        ("outside the allowed folders", r"allowed working director|blocked\. For security"),
        ("classifier", r"classifier"),
        ("needs approval", r"requires approval|haven't granted|requested permissions|was blocked"),
    ),
    FAILED: (
        ("missing path", r"does not exist|No such file|can't open file|Is a directory|EISDIR"),
        ("edit mismatch", r"String to replace not found|matches of the string to replace|No changes to make|has not been read yet|modified since read"),
        ("rejected input", r"report not written|task not written|is longer than \d+|input rejected"),
        (
            "bad option",
            r"unrecognized arguments|unknown option|invalid option|invalid choice|the following arguments are required|\busage:|InputValidationError",
        ),
        ("missing command or module", r"command not found|No module named"),
        ("unknown git revision", r"unknown revision|bad revision|unable to resolve revision|not a git repository"),
        ("no permission on a path", r"EACCES|[Pp]ermission denied"),
    ),
    CUT: (  # the mark of the tool that cut, where it puts it: a result may quote one
        (
            "output cut",
            (
                r"\A\s*(?:<persisted-output>|Output too large)|^\.\.\. \d+ more lines in \S+$"
                r"|^\.\.\. (?:\d+ )?more \w+\s*\Z|^\[full output: [^\n]*\s*\Z"
            ),
        ),
    ),
}
PATTERNS = {outcome: [(kind, re.compile(text, re.M)) for kind, text in rows] for outcome, rows in KINDS.items()}


class StageRecords(Protocol):
    """What this section reads of a stage (run_numbers.Stage)."""

    @property
    def sessions(self) -> list[dict]: ...
    @property
    def metrics(self) -> list[dict]: ...
    @property
    def folder(self) -> str: ...


def outcome_of(text: str, is_error: bool) -> tuple[str, str] | None:
    """-> (outcome, kind) of the tool result TEXT; None for a call that worked and for the red result of a check."""
    head = text[:HEAD_CHARS]
    if is_error and not RESULT_OF_A_CHECK.search(head):
        for outcome in (FAILED,) if head.startswith(RAN) else (REFUSED, FAILED):
            if kind := next((k for k, p in PATTERNS[outcome] if p.search(head)), ""):
                return outcome, kind
    return next(((CUT, k) for k, p in PATTERNS[CUT] if p.search(text)), None)


def _answers(events: Iterable[dict]) -> Iterator[tuple[str, float, list[str]]]:
    """-> (message id, price weight, ids of its calls) of each record of a model answer. An answer may have several records: the last one has its full use."""
    for ev in events:
        msg = ev.get("message")
        if ev.get("type") != "assistant" or not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
            continue
        used = (msg["usage"].get(key) for key in USAGE_KEYS.values())
        weight = prices.cost(msg.get("model"), *(n if isinstance(n, int) else 0 for n in used)) or 0.0
        yield str(msg.get("id")), weight, [str(b.get("id")) for b in blocks(ev) if b.get("type") == "tool_use"]


def _call_shares(events: Sequence[dict]) -> dict[str, float]:
    """-> {call id: its part of the cost of the session}: the part of its answer, split evenly among the calls of that answer. Empty without a price."""
    weights: dict[str, float] = {}
    calls: dict[str, list[str]] = {}
    for answer, weight, ids in _answers(events):
        weights[answer] = weight
        calls[answer] = list(dict.fromkeys([*calls.get(answer, []), *ids]))
    whole = sum(weights.values())
    return {call: weights[answer] / whole / len(ids) for answer, ids in calls.items() for call in ids} if whole else {}


def read(path: str) -> list[tuple[str, str, float | None]]:
    """-> (outcome, kind, part of the session's cost) of each call of the transcript PATH that gave nothing; the part is None when no answer has a price."""
    events = list(read_events(path))
    shares = _call_shares(events)
    found: dict[str, tuple[str, str, float | None]] = {}
    for ev in events:
        for b in blocks(ev):
            if b.get("type") == "tool_result" and (hit := outcome_of(result_text(b), bool(b.get("is_error")))):
                call = str(b.get("tool_use_id"))
                found[call] = (*hit, shares.get(call, 0.0) if shares else None)
    return list(found.values())


def _top(kinds: collections.Counter[str]) -> dict[str, int]:
    return dict(sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_KINDS])


def _from_transcripts(costs: dict[str, float], paths: dict[str, str]) -> dict[str, Any]:
    """-> the counts of the sessions PATHS ({session id: transcript}), with COSTS the USD of each."""
    counts: collections.Counter[str] = collections.Counter()
    kinds: collections.Counter[str] = collections.Counter()
    usd, priced = 0.0, True
    for sid, path in paths.items():
        for outcome, kind, part in read(path):
            counts[outcome] += 1
            kinds[kind] += 1
            priced = priced and part is not None
            usd += costs[sid] * (part or 0.0)
    whole = sum(costs[sid] for sid in paths)
    cost = {"usd": round(usd, 2), "share": round(usd / whole, 3)} if priced and whole else {"usd": None, "share": None}
    return {**{outcome: counts[outcome] for outcome in OUTCOMES}, **cost, "top": _top(kinds), "from": "transcripts"}


def _from_log(role: str, log: Sequence[dict]) -> dict[str, Any]:
    """-> the counts of ROLE from the guard log rows LOG: refusals of our own hooks only. None for what the log does not hold."""
    rules = collections.Counter(str(r.get("rule")) for r in log if r.get("agent") == role)
    known = bool(rules)
    return {
        REFUSED: rules.total() if known else None,
        FAILED: None,
        CUT: None,
        "usd": None,
        "share": None,
        "top": _top(rules),
        "from": "guard log" if known else "",
    }


def _role(role: str, rows: Sequence[dict], log: Sequence[dict], find: Callable[[str], str | None]) -> dict[str, Any]:
    """-> the counts of the sessions ROWS of ROLE, from their transcripts, or from the guard log rows LOG when none has one."""
    costs: dict[str, float] = collections.defaultdict(float)
    for r in rows:
        costs[str(r.get("sid") or "")] += float(r.get("cost_usd") or 0)
    paths = {sid: path for sid in costs if sid and (path := find(sid))}
    return {"sessions": len(rows), "transcripts": len(paths), **(_from_transcripts(costs, paths) if paths else _from_log(role, log))}


def _on_claude(r: dict) -> bool:
    return (r.get("provider") or CLAUDE_PROVIDER) == CLAUDE_PROVIDER


def _other_provider(rows: Sequence[dict]) -> dict[str, int] | None:
    """-> the refused calls of the sessions on a second provider, those of a failed run that claude then did again included; None when there was none."""
    ran = [r for r in rows if not _on_claude(r)]
    fell_back = [r for r in rows if _on_claude(r) and r.get(SESS_VIBE_REFUSED)]
    if not ran and not fell_back:
        return None
    refused = sum(int(r.get(SESS_DENIAL_COUNT) or len(r.get("denied") or ())) for r in ran)
    return {"sessions": len(ran), REFUSED: refused, "refused_in_failed_runs": sum(len(r[SESS_VIBE_REFUSED]) for r in fell_back)}


def numbers(stages: Sequence[StageRecords], find: Callable[[str], str | None]) -> dict[str, Any]:
    """-> {"roles": {role: counts, cost, top kinds}, "other_provider": its line}. FIND gives the transcript of a session id. A resumed session has several
    rows and one transcript, which counts once with the cost of all its rows."""
    log = [row for s in stages for row in denial_log.rows(os.path.join(s.folder, SCRATCH_DIR))]
    sessions = [r for s in stages for r in s.sessions]
    by_role: dict[str, list[dict]] = collections.defaultdict(list)
    for r in filter(_on_claude, sessions):
        by_role[str(r.get("agent") or "?")].append(r)
    for s in stages:
        by_role[FIXER] += [r for r in s.metrics if r.get("ev") == EV_FIXER_RUN]
    ordered = sorted(((role, rows) for role, rows in by_role.items() if rows), key=lambda kv: (-len(kv[1]), kv[0]))
    return {"roles": {role: _role(role, rows, log, find) for role, rows in ordered}, "other_provider": _other_provider(sessions)}


def _role_line(r: dict[str, Any]) -> str:
    sessions = f"{r['sessions']} session{'' if r['sessions'] == 1 else 's'}"
    if not r["from"]:
        return f"{sessions}, not recorded"
    counts = ", ".join(f"{'not recorded' if r[o] is None else r[o]} {o}" for o in OUTCOMES)
    cost = "cost not recorded" if r["usd"] is None else f"~${r['usd']:.2f} ({r['share']:.0%})"
    source = f"{r['transcripts']} with a transcript" if r["from"] == "transcripts" else "from the guard log"
    return f"{sessions} ({source}): {counts}, {cost}"


def cells(n: dict[str, Any]) -> dict[str, str]:
    """-> {row label: text} of the numbers N: a line per role with its most frequent kinds below it, and one line for the second provider."""
    out = {}
    for role, r in n["roles"].items():
        out[role] = _role_line(r)
        if r["top"]:
            out[f"{role}: most"] = "; ".join(f"{kind} {count}" for kind, count in r["top"].items())
    other = n["other_provider"]
    text = "no session"
    if other:
        noun = "session" if other["sessions"] == 1 else "sessions"
        text = f"{other['sessions']} {noun}: {other[REFUSED]} refused, {other['refused_in_failed_runs']} more in runs that claude did again"
    return {**out, "second provider": text}
