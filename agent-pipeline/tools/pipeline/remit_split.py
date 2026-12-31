"""Remit split of an auditor report: which FAIL / should-fix lines block a FIXES verdict and which are ignored (out of remit, older files, open roadmap items). Imports no audit step module, so the audit and the orchestrator both reach it without a cycle."""

import os
import re
from collections.abc import Iterable

from .audit_batch import ARCH_AGENT, SEC_AGENT, covers_security
from .configuration import (
    AUDIT_ESCALATE_SUFFIX,
    AUDITOR_REMIT,
    AUDITORS,
    CLEAN,
    FIXES,
    PHASE_STAGE_PARTS,
    PLAN_FILE,
    REMIT_MATCH_CHARS,
    SEVERE_PATTERN,
    WORK_DIR,
    project,
)
from .configuration.event_causes import EVENT_ASKED_KEY
from .configuration.status_marks import FINDING_ID_KEY, STATUS_FENCE
from .entry_leftovers import security_findings
from .open_findings import WHOLE_REPORT, base_audit, listed
from .ranked_lines import NOT_BLOCKING_HEADINGS
from .util import read_text


def checklist_items(text) -> list[str]:
    """-> the `- ` item lines of the `## Acceptance checklist` section of a Plan.md text ([] when there is no section)."""
    head = "## Acceptance checklist"
    if head not in text:
        return []
    body = text.split(head, 1)[1].split("\n## ", 1)[0]
    return [ln.strip() for ln in body.splitlines() if ln.lstrip().startswith("- ")]


def remit_items(items, topics) -> list[str]:
    """-> the checklist items that touch one of the remit `topics` (case-insensitive substring)."""
    return [it for it in items if any(t.lower() in it.lower() for t in topics)]


def plan_rel(stage) -> str:
    """-> the Plan.md path (below the run dir) of a stage; stage `F/phases/NN-x` uses `.work/F/Plan.md`."""
    parts = stage.split("/")
    if len(parts) >= PHASE_STAGE_PARTS and parts[1] == "phases":
        return os.path.join(WORK_DIR, parts[0], PLAN_FILE)
    return os.path.join(WORK_DIR, stage, PLAN_FILE)


_SEVERE_RE = re.compile(SEVERE_PATTERN, re.I)


def out_of_remit_split(report, items, topics) -> tuple[list[str], list[str]]:
    """-> (ignored, severe). `ignored`: report lines that name a checklist item outside the remit `topics`; `severe`: the other lines that still say FAIL / blocker / should-fix."""
    outside = [it.lstrip("- ").lower()[:REMIT_MATCH_CHARS] for it in items if it not in remit_items(items, topics)]
    ignored, severe = [], []
    for ln in report.splitlines():
        if any(o and o in ln.lower() for o in outside):
            if _SEVERE_RE.search(ln):
                ignored.append(ln.strip())
        elif _SEVERE_RE.search(ln):
            severe.append(ln.strip())
    return ignored, severe


_SHOULD_FIX_RE = re.compile(r"should[- ]fix", re.I)
_HARD_RE = re.compile(r"\b(FAIL|blocker)\b", re.I)


def roadmap_split(report, roadmap_text) -> tuple[list[str], list[str]]:
    """-> (listed, severe). `severe`: every report line that says FAIL / blocker / should-fix (or another severity word). `listed`: the should-fix lines whose text (first REMIT_MATCH_CHARS chars, lower case) occurs in the roadmap; a FAIL or blocker line is never listed."""
    road = roadmap_text.lower()
    listed, severe = [], []
    for ln in report.splitlines():
        if not _SEVERE_RE.search(ln):
            continue
        severe.append(ln.strip())
        text = ln.strip().lstrip("- ")
        key = (text.split(":", 1)[1] if ":" in text else text).strip().lower()[:REMIT_MATCH_CHARS]
        if key and _SHOULD_FIX_RE.search(ln) and not _HARD_RE.search(ln) and key in road:
            listed.append(ln.strip())
    return listed, severe


def older_split(report) -> tuple[list[str], list[str]]:
    """-> (severe, older). `older`: the severe lines under a section that never blocks (NOT_BLOCKING_HEADINGS, up to the next `## ` heading): findings in files the fix commits did not touch, or outside the entries of the feature; `severe`: every other FAIL / blocker / should-fix line. Without such a heading `older` is []."""
    severe: list[str] = []
    older: list[str] = []
    in_older = False
    for ln in report.splitlines():
        if ln.strip().startswith("## "):
            in_older = ln.strip() in NOT_BLOCKING_HEADINGS
            continue
        if _SEVERE_RE.search(ln):
            (older if in_older else severe).append(ln.strip())
    return severe, older


def _word(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")


def _set_apart(report: str, ids: Iterable[str]) -> bool:
    """-> True when REPORT names each finding id of IDS under a heading that never blocks and nowhere else in its text."""
    aside: list[str] = []
    main: list[str] = []
    inside = False
    for line in report.split(f"```{STATUS_FENCE}", 1)[0].splitlines():
        if line.strip().startswith("## "):
            inside = line.strip() in NOT_BLOCKING_HEADINGS
        else:
            (aside if inside else main).append(line)
    return all(any(map(_word(name).search, aside)) and not any(map(_word(name).search, main)) for name in ids)


def _asked_without_ids(d) -> bool:
    """-> True when the audit before dispatch D left findings without ids: D names the whole report, or is a re-audit an older version started."""
    asked = d.get(EVENT_ASKED_KEY)
    if asked is None:
        return base_audit(step := d.get("task") or "") != step.removesuffix(AUDIT_ESCALATE_SUFFIX)
    return any(row["id"] == WHOLE_REPORT for row in asked)


def _older_only(d, v, body):
    """-> the older-file lines of an auditor's FIXES re-audit whose every severe line sits under the older-files heading (older_split); [] otherwise, also
    when a blocking finding of its status block is named anywhere else or nowhere. Those findings are in files the fix commits did not touch and never
    block. After a report that listed no ids nobody can tell a new finding there from an earlier one that is still open, so its FIXES stands."""
    if d["role"] not in AUDITORS or v != FIXES or _asked_without_ids(d):
        return []
    severe, older = older_split(body)
    ids = [item[FINDING_ID_KEY] for item in listed(body) if isinstance(item.get(FINDING_ID_KEY), str)]
    return older if not severe and _set_apart(body, ids) else []


def _roadmap_only(a, cfg, d, v, body) -> list[str]:
    """-> the should-fix lines of an auditor's FIXES when every severe line of it repeats an open roadmap item; [] otherwise."""
    rel = cfg.get("roadmap_file", "")
    road = os.path.realpath(os.path.join(a.dir, rel)) if rel else ""
    inside = road and os.path.commonpath([road, os.path.realpath(a.dir)]) == os.path.realpath(a.dir)  # an absolute or ../ path never leaves the repo
    if d["role"] not in AUDITORS or v != FIXES or not inside or not os.path.isfile(road):
        return []
    listed, severe = roadmap_split(body, read_text(road))
    return listed if len(listed) == len(severe) else []


def _remit(remit, role, evs) -> tuple[str, ...]:
    """-> the remit topics of ROLE. The arch audit of a stage whose log EVS dispatched no sec-auditor (the combined small-batch audit, audit_batch) covers
    security too, so its remit holds the sec-auditor topics as well."""
    topics = tuple(remit[role])
    if role == ARCH_AGENT and covers_security(role, evs):
        topics += tuple(remit.get(SEC_AGENT, ()))
    return topics


def remit_verdict(a, d, v, body, evs=()):
    """EVS: the events of the stage log (_remit reads which audits ran). -> (verdict, ignored lines). An auditor's FIXES caused only by FAIL lines on Plan.md checklist items outside its remit becomes CLEAN: those findings are logged as ignored, not fixed.
    An auditor's FIXES whose every severe line is a should-fix that repeats an open roadmap item (pipeline.json `roadmap_file`) becomes CLEAN the same way.
    A critical or high security finding outside the entries (entry_leftovers.security_findings) keeps the FIXES."""
    if v == FIXES and security_findings(a.dir, d, body, evs):
        return v, []
    cfg = project(a.dir)
    known = _roadmap_only(a, cfg, d, v, body) or _older_only(d, v, body)
    if known:
        return CLEAN, known

    remit = cfg.get("auditor_remit", AUDITOR_REMIT)
    if d["role"] not in remit or v != FIXES:
        return v, []
    items = checklist_items(read_text(os.path.join(a.dir, plan_rel(a.stage))))
    ignored, severe = out_of_remit_split(body, items, _remit(remit, d["role"], evs)) if items else ([], [])
    return (CLEAN, ignored) if ignored and not severe else (v, [])
