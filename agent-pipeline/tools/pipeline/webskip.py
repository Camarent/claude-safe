"""webskip: the visible record of what a stage lands without proof: a browser check without browser tools, a scenario an examiner could not run, and an entry
that is not met after its last fix round."""

import glob
import json
import os
from typing import Any

from . import gate_hide
from .configuration import (
    BROWSER_MCP_SERVER,
    EV_REPORT,
    EV_SKIP,
    FIXES,
    MCP_TOOL_PREFIX,
    ORCH_LOG,
    PHASES_DIR,
    UX_SKIP_LINE,
    UX_SKIP_STEP,
    WEBTEST_OWN_TESTS_LINE,
    WEBTEST_SKIP_LINE,
    WEBTEST_SKIP_MARK,
    WEBTEST_STEP,
)
from .configuration.entry_flow import EXAM_RERUN_FILE, EXAMINER_STEP_PREFIX, SKIPPED_LOOK, UNCHECKED_KEY, UNCHECKED_LINE, UNEXAMINED_KEY, UNEXAMINED_REASON
from .configuration.event_causes import EVENT_OPEN_KEY
from .configuration.exam_fixes import PROOF_LOST_LINE, PROOF_LOST_STATES, UNMET_LINE
from .feature_entries import entry_of_step
from .stagedir import resolve_stage
from .util import read_jsonl, read_text, work_path

SKIP_CMDS = ("webskip", "uxskip")  # the `ops_steps.py` commands that record a check that did not run: VERDICT SKIPPED, never DONE


def line(ids: str, own_tests: bool = False) -> str:
    """-> the `UNVERIFIED-WEB: skipped: ...` line for the tasks IDS (a string). The reason is OWN_TESTS (own_browser_tests), else no browser tools."""
    if own_tests:
        return WEBTEST_OWN_TESTS_LINE.format(ids=ids)
    return WEBTEST_SKIP_LINE.format(tools=MCP_TOOL_PREFIX + BROWSER_MCP_SERVER, ids=ids)


def ux_line() -> str:
    """-> the `UNVERIFIED-WEB: skipped: no ux block ...` line of a ui stage whose AUDIT.md has no ux block."""
    return UX_SKIP_LINE


def _skipped(skip: dict[str, Any]) -> dict[str, Any]:
    """-> the SKIP event of a look as the report event of an examiner that could run nothing."""
    return {UNCHECKED_KEY: [SKIPPED_LOOK.format(note=skip.get("note") or "no reason given")], UNEXAMINED_KEY: True}


def _newest_examined(root: str, kinds: tuple[str, ...] = (EV_REPORT, EV_SKIP)) -> dict[str, dict[str, Any]]:
    """-> newest_of the log of the stage folder ROOT."""
    return newest_of(read_jsonl(os.path.join(root, ORCH_LOG)), kinds)


def newest_of(evs: list[dict[str, Any]], kinds: tuple[str, ...] = (EV_REPORT, EV_SKIP)) -> dict[str, dict[str, Any]]:
    """-> {entry id: the newest examiner event of one of KINDS} of the stage log EVS. A later look's event holds what is still
    open of the first look too (audit_intake). A step of an older version that names no entry stands under its step id. The skip of a look counts as an
    examination that could run nothing: nobody knows what the entry does now."""
    return {
        entry_of_step(step) or step: _skipped(e) if e["ev"] == EV_SKIP else e
        for e in evs
        if e.get("ev") in kinds and (step := str(e.get("task") or "")).startswith(EXAMINER_STEP_PREFIX)
    }


def unchecked_of(d: str, stage: str, entry: str) -> list[str]:
    """-> the scenarios of ENTRY the newest examiner of the stage (project D) could not run."""
    return _newest_examined(resolve_stage(d, stage), (EV_REPORT,)).get(entry, {}).get(UNCHECKED_KEY, [])


def _unchecked_lines(root: str) -> list[str]:
    """-> one line per scenario an examiner of the stage folder ROOT could not run."""
    return [UNCHECKED_LINE.format(entry=entry, text=text) for entry, e in _newest_examined(root).items() for text in e.get(UNCHECKED_KEY, [])]


def unmet_of(evs: list[dict[str, Any]]) -> dict[str, str]:
    """-> {entry id: the findings that are open} of the entries the newest examiner in the stage log EVS found not met."""
    return _unmet(newest_of(evs))


def _unmet(newest: dict[str, dict[str, Any]]) -> dict[str, str]:
    """-> unmet_of for the events NEWEST (newest_of)."""
    open_ones = {entry: e for entry, e in newest.items() if e.get("verdict") == FIXES}
    texts = {
        entry: "; ".join(f"{row['id']} {row['text']}" for row in e.get(EVENT_OPEN_KEY) or ()) or str(e.get("reason") or "") for entry, e in open_ones.items()
    }
    return {entry: gate_hide.masked(text) for entry, text in texts.items()}  # it goes into the pull request and the backlog


def unmet_lines(evs: list[dict[str, Any]]) -> list[str]:
    """-> one line per entry of unmet_of."""
    return [UNMET_LINE.format(entry=entry, text=text) for entry, text in unmet_of(evs).items()]


def _lost_lines(root: str, newest: dict[str, dict[str, Any]]) -> list[str]:
    """-> one line per finding whose proof script could not tell anything when it last ran, for the entries that are not listed as open in NEWEST (newest_of) of
    the stage folder ROOT: no script proved that such an entry is met."""
    lines = []
    for entry, event in newest.items():
        if event.get("verdict") == FIXES or event.get(UNEXAMINED_KEY):
            continue
        record = json.loads(read_text(work_path(root, EXAM_RERUN_FILE.format(entry=entry))) or "{}")
        for name, row in record.get("findings", {}).items():
            if state := PROOF_LOST_STATES.get(row["state"]):
                lines.append(gate_hide.masked(PROOF_LOST_LINE.format(entry=entry, finding=name, state=state, said=row["said"])))
    return lines


def open_proofs(root: str, evs: list[dict[str, Any]]) -> list[str]:
    """-> what the one who merges the stage in folder ROOT (its log EVS) must know of its entries: those not met, and those a script could not judge."""
    return [*unmet_lines(evs), *_lost_lines(root, newest_of(evs))]


def _feature_looks(feature_dir: str) -> dict[str, dict[str, Any]]:
    """-> {entry id: its newest examiner event} over all phases of the feature in FEATURE_DIR."""
    found: dict[str, dict[str, Any]] = {}
    for folder in (feature_dir, *sorted(glob.glob(os.path.join(glob.escape(feature_dir), PHASES_DIR, "*")))):
        found |= _newest_examined(folder)
    return found


def unexamined(feature_dir: str) -> dict[str, str]:
    """-> {entry id: reason} of the entries of the feature in FEATURE_DIR whose examiner could run no scenario at all, or was skipped."""
    found = _feature_looks(feature_dir)
    return {entry: UNEXAMINED_REASON.format(text="; ".join(e[UNCHECKED_KEY])) for entry, e in found.items() if e.get(UNEXAMINED_KEY)}


def unmet(feature_dir: str) -> dict[str, str]:
    """-> unmet_of over all phases of the feature in FEATURE_DIR."""
    return _unmet(_feature_looks(feature_dir))


def skips(d: str, stage: str) -> list[str]:
    """-> the distinct lines of the checks of the stage (project D) that did not run: the UNVERIFIED-WEB lines of the browser-check and ux-skip reports, then
    the entries that are not met and the scenarios no examiner could run."""
    root = resolve_stage(d, stage)
    found: list[str] = []
    for f in sorted(
        glob.glob(os.path.join(root, "reports", f"report-{WEBTEST_STEP}*.md"))
        + glob.glob(os.path.join(root, f"report-{WEBTEST_STEP}*.md"))
        + glob.glob(os.path.join(root, "reports", f"report-{UX_SKIP_STEP}*.md"))
    ):
        found += [x.strip() for x in read_text(f).splitlines() if x.startswith(WEBTEST_SKIP_MARK)]
    return list(dict.fromkeys([*found, *open_proofs(root, read_jsonl(os.path.join(root, ORCH_LOG))), *_unchecked_lines(root)]))
