"""webskip: the visible record of a check that could not run: a browser check without browser tools, and a scenario an examiner could not run."""

import glob
import os
from typing import Any

from .configuration import EV_REPORT, ORCH_LOG, UX_SKIP_LINE, UX_SKIP_STEP, WEBTEST_SKIP_LINE, WEBTEST_SKIP_MARK, WEBTEST_STEP, webtest_tools_missing
from .configuration.entry_flow import EXAMINER_STEP_PREFIX, UNCHECKED_KEY, UNCHECKED_LINE
from .entry_cards import entry_of_step
from .stagedir import resolve_stage
from .util import read_jsonl, read_text


def line(cfg: dict[str, Any], ids: str) -> str:
    """-> the `UNVERIFIED-WEB: skipped: no browser tools ...` line for the tasks IDS (a string)."""
    return WEBTEST_SKIP_LINE.format(tools=", ".join(webtest_tools_missing(cfg)), ids=ids)


def ux_line() -> str:
    """-> the `UNVERIFIED-WEB: skipped: no ux block ...` line of a ui stage whose AUDIT.md has no ux block."""
    return UX_SKIP_LINE


def _unchecked_lines(root: str) -> list[str]:
    """-> one line per scenario an examiner of the stage folder ROOT could not run; the newest report of an entry counts."""
    newest = {
        entry_of_step(step) or step: e.get(UNCHECKED_KEY, [])
        for e in read_jsonl(os.path.join(root, ORCH_LOG))
        if e.get("ev") == EV_REPORT and (step := str(e.get("task") or "")).startswith(EXAMINER_STEP_PREFIX)
    }
    return [UNCHECKED_LINE.format(entry=entry, text=text) for entry, texts in newest.items() for text in texts]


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
