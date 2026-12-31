"""Remit split of an auditor report: which FAIL / should-fix lines block a FIXES verdict and which are ignored (out of remit, older files, open roadmap items). Imports only configuration and util, so the audit and the orchestrator both reach it without a cycle."""

import os
import re
from collections.abc import Iterator

from .audit_batch import ARCH_AGENT, SEC_AGENT, covers_security
from .configuration import (
    AUDIT_ESCALATE_SUFFIX,
    AUDITOR_REMIT,
    AUDITORS,
    AUDITS_DIR,
    CLEAN,
    FIXES,
    PHASE_STAGE_PARTS,
    PLAN_FILE,
    REAUDIT_OLDER_HEADING,
    REMIT_MATCH_CHARS,
    SEVERE_PATTERN,
    WORK_DIR,
    project,
)
from .configuration.entry_flow import OFF_ENTRY_HEADING
from .entry_leftovers import security_findings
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


NOT_BLOCKING_HEADINGS = (REAUDIT_OLDER_HEADING, OFF_ENTRY_HEADING)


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


_ID_RE = re.compile(r"[A-Z]{1,3}-?\d+")  # the id of a finding (`S1`, `A-12`)
_ID_WORDS = 3  # the id stands among the first words of its line: `- S1 high:`, `- should-fix S1:`
_WORD_RE = re.compile(r"\w[\w-]*")


def _finding_id(line: str) -> str:
    """-> the id of the finding that report LINE names, "" when it names none."""
    return next((word for word in _WORD_RE.findall(line)[:_ID_WORDS] if _ID_RE.fullmatch(word)), "")


def _finding_key(line: str) -> str:
    """-> the text of a finding LINE for a comparison: lower case words without its id and its severity words."""
    text = _SEVERE_RE.sub(" ", line.replace(_finding_id(line), " ", 1) if _finding_id(line) else line)
    return " ".join(_WORD_RE.findall(text.lower()))


def _in_sections(report: str) -> Iterator[tuple[bool, str]]:
    """-> (whether it stands under a heading that never blocks, line) for each line of REPORT that is no `## ` heading."""
    aside = False
    for line in report.splitlines():
        if line.strip().startswith("## "):
            aside = line.strip() in NOT_BLOCKING_HEADINGS
        else:
            yield aside, line.strip()


def _known(line: str, prior: list[str]) -> bool:
    """-> True when the finding text of LINE is that of a line of PRIOR: one holds the first REMIT_MATCH_CHARS characters of the other."""
    key = _finding_key(line)
    for old in map(_finding_key, filter(_SEVERE_RE.search, prior)):
        head = old[:REMIT_MATCH_CHARS]
        if (key and key[:REMIT_MATCH_CHARS] in old) or (len(head) == REMIT_MATCH_CHARS and head in key):
            return True
    return False


def still_open(report: str, earlier: list[str]) -> bool:
    """-> True when REPORT lists, under a heading that never blocks, a severe finding whose id or text a report of EARLIER has in a section that blocks:
    it was not fixed, whatever file it is in."""
    prior = [line for text in earlier for aside, line in _in_sections(text) if not aside]
    ids = {found for line in prior if (found := _finding_id(line))}
    heading_id = ""
    for aside, line in _in_sections(report):
        if line.startswith("#"):
            heading_id = _finding_id(line)
        if aside and _SEVERE_RE.search(line) and ((_finding_id(line) or heading_id) in ids or _known(line, prior)):
            return True
    return False


def _earlier_reports(a, step: str) -> list[str]:
    """-> the texts of the reports that re-audit STEP follows (`audit-sec-3`: audit-sec.md and audit-sec-2.md); [] for a first pass."""
    m = re.fullmatch(r"(.+)-(\d+)", step.removesuffix(AUDIT_ESCALATE_SUFFIX))
    if not m:
        return []
    names = [m[1], *(f"{m[1]}-{n}" for n in range(2, int(m[2])))]
    return [read_text(os.path.join(a.dir, WORK_DIR, a.stage, AUDITS_DIR, f"{name}.md")) for name in names]


def _older_only(d, v, body, earlier=()):
    """-> the older-file lines of an auditor's FIXES re-audit whose every severe line sits under the older-files heading (older_split); [] otherwise. Those findings are in files the fix commits did not touch and never block, but for one that a report of EARLIER already asked to fix (still_open)."""
    if d["role"] not in AUDITORS or v != FIXES:
        return []
    severe, older = older_split(body)
    return [] if severe or still_open(body, list(earlier)) else older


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
    known = _roadmap_only(a, cfg, d, v, body) or _older_only(d, v, body, _earlier_reports(a, d.get("task") or ""))
    if known:
        return CLEAN, known

    remit = cfg.get("auditor_remit", AUDITOR_REMIT)
    if d["role"] not in remit or v != FIXES:
        return v, []
    items = checklist_items(read_text(os.path.join(a.dir, plan_rel(a.stage))))
    ignored, severe = out_of_remit_split(body, items, _remit(remit, d["role"], evs)) if items else ([], [])
    return (CLEAN, ignored) if ignored and not severe else (v, [])
