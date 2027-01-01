"""webskip: the visible record of a check that could not run: a browser check without browser tools, and a scenario an examiner could not run."""

import glob
import os
from typing import Any

from .configuration import (
    BROWSER_MCP_SERVER,
    EV_REPORT,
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
from .configuration.entry_flow import EXAMINER_STEP_PREFIX, UNCHECKED_KEY, UNCHECKED_LINE, UNEXAMINED_KEY, UNEXAMINED_REASON
from .feature_entries import entry_of_step
from .stagedir import resolve_stage
from .util import read_jsonl, read_text

SKIP_CMDS = ("webskip", "uxskip")  # the `ops_steps.py` commands that record a check that did not run: VERDICT SKIPPED, never DONE


def line(ids: str, own_tests: bool = False) -> str:
    """-> the `UNVERIFIED-WEB: skipped: ...` line for the tasks IDS (a string). The reason is OWN_TESTS (own_browser_tests), else no browser tools."""
    if own_tests:
        return WEBTEST_OWN_TESTS_LINE.format(ids=ids)
    return WEBTEST_SKIP_LINE.format(tools=MCP_TOOL_PREFIX + BROWSER_MCP_SERVER, ids=ids)


def ux_line() -> str:
    """-> the `UNVERIFIED-WEB: skipped: no ux block ...` line of a ui stage whose AUDIT.md has no ux block."""
    return UX_SKIP_LINE


def _newest_examined(root: str) -> dict[str, dict[str, Any]]:
    """-> {entry id: the newest examiner report event} of the stage folder ROOT. A second look's event holds what is still
    open of the first look too (audit_intake). A step of an older version that names no entry stands under its step id."""
    return {
        entry_of_step(step) or step: e
        for e in read_jsonl(os.path.join(root, ORCH_LOG))
        if e.get("ev") == EV_REPORT and (step := str(e.get("task") or "")).startswith(EXAMINER_STEP_PREFIX)
    }


def unchecked_of(d: str, stage: str, entry: str) -> list[str]:
    """-> the scenarios of ENTRY the newest examiner of the stage (project D) could not run."""
    return _newest_examined(resolve_stage(d, stage)).get(entry, {}).get(UNCHECKED_KEY, [])


def _unchecked_lines(root: str) -> list[str]:
    """-> one line per scenario an examiner of the stage folder ROOT could not run."""
    return [UNCHECKED_LINE.format(entry=entry, text=text) for entry, e in _newest_examined(root).items() for text in e.get(UNCHECKED_KEY, [])]


def unexamined(feature_dir: str) -> dict[str, str]:
    """-> {entry id: reason} of the entries of the feature in FEATURE_DIR whose examiner could run no scenario at all."""
    found: dict[str, dict[str, Any]] = {}
    for folder in (feature_dir, *sorted(glob.glob(os.path.join(glob.escape(feature_dir), PHASES_DIR, "*")))):
        found |= _newest_examined(folder)
    return {entry: UNEXAMINED_REASON.format(text="; ".join(e[UNCHECKED_KEY])) for entry, e in found.items() if e.get(UNEXAMINED_KEY)}


def skips(d: str, stage: str) -> list[str]:
    """-> the distinct lines of the checks of the stage (project D) that did not run: the UNVERIFIED-WEB lines of the browser-check and ux-skip reports, then
    the scenarios no examiner could run."""
    root = resolve_stage(d, stage)
    found: list[str] = []
    for f in sorted(
        glob.glob(os.path.join(root, "reports", f"report-{WEBTEST_STEP}*.md"))
        + glob.glob(os.path.join(root, f"report-{WEBTEST_STEP}*.md"))
        + glob.glob(os.path.join(root, "reports", f"report-{UX_SKIP_STEP}*.md"))
    ):
        found += [x.strip() for x in read_text(f).splitlines() if x.startswith(WEBTEST_SKIP_MARK)]
    return list(dict.fromkeys([*found, *_unchecked_lines(root)]))
