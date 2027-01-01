"""Nits store: the nit and inherited findings of each review report, one JSON file per report in the feature's nits folder."""

import json
import logging
import os
import re
from collections.abc import Collection

from .backlog_file import BacklogError, BacklogStore, fit_text
from .configuration import (
    BACKLOG_DETAIL_MAX,
    BACKLOG_DONE_MAX,
    BACKLOG_NIT_DONE,
    BACKLOG_NIT_FIX_RE,
    BACKLOG_NIT_KIND,
    BACKLOG_NIT_PROBLEM,
    BACKLOG_NOTES_DONE,
    BACKLOG_NOTES_PROBLEM,
    BACKLOG_PROBLEM_MAX,
    NITS_DIR,
    PHASES_DIR,
    SEVERITY_INHERITED,
    SEVERITY_NIT,
    WORK_DIR,
)
from .configuration.status_marks import FINDINGS_KEY
from .configuration.tuning import CONFIRMATION_TEXT_RE, NO_DEFECT_TEXT_RE
from .util import write_text
from .verdicts import status_block

logger = logging.getLogger(__name__)

KEPT_SEVERITIES = (SEVERITY_NIT, SEVERITY_INHERITED)  # the findings the store keeps; the others stay in the report
NON_FINDING_RES = (
    CONFIRMATION_TEXT_RE,
    NO_DEFECT_TEXT_RE,
)  # a kept-severity item whose whole text matches one of these is a confirmation or a no-defect line, not a finding
JSON_SUFFIX = ".json"
NITS_ERROR_KEY = "nits_error"  # report event field: why the report's nits file was not stored (report_nits); absent when it was


class NitsError(ValueError):
    """A nits file cannot be read: its path and the reason are in the message."""


def split_stage(stage: str) -> tuple[str, str]:
    """-> (feature, name): a phase stage `FEATURE/phases/NN` gives its feature and its phase folder name; a plain stage is its own feature and name."""
    feature, sep, phase = stage.partition(f"/{PHASES_DIR}/")
    return (feature, phase) if sep else (stage, stage)


def nits_folder(root: str, feature: str) -> str:
    """-> the nits folder of a feature inside the work folder of the workspace `root`."""
    return os.path.join(root, WORK_DIR, feature, NITS_DIR)


def _is_non_finding(finding: dict) -> bool:
    """-> True when the finding's whole text is a confirmation (`C3: DONE.`) or a no-defect line (`No defects found.`): it is not a nit."""
    text = str(finding.get("text", "")).strip()
    return any(pattern.fullmatch(text) for pattern in NON_FINDING_RES)


def write_nits(root: str, stage: str, report_id: str, findings: list[dict]) -> str | None:
    """Write the nit and inherited findings of one report (area kept) to its file, overwriting an earlier write of the same report. -> the file path, or None when the report has no such finding: no file is written, and an earlier file of the report is removed."""
    feature, name = split_stage(stage)
    path = os.path.join(nits_folder(root, feature), f"{name}-{report_id}{JSON_SUFFIX}")
    kept = [dict(f) for f in findings if f.get("severity") in KEPT_SEVERITIES and not _is_non_finding(f)]
    if not kept:
        if os.path.exists(path):
            os.remove(path)
        return None
    write_text(path, json.dumps(kept, indent=2, ensure_ascii=False) + "\n")
    return path


def report_nits(root: str, stage: str, report_id: str, body: str) -> str:
    """Store the nit and inherited findings of the review report BODY (its status block list). -> "" when stored or when the report has no list;
    otherwise the store error text, logged with the report id and the path. A malformed list stores nothing: the findings check re-runs the reviewer."""
    block = status_block(body)
    findings = block.get(FINDINGS_KEY) if block else None
    if not isinstance(findings, list):
        return ""
    try:
        write_nits(root, stage, report_id, findings)
    except OSError as err:
        logger.error("nits of review %s not stored: %s", report_id, err)
        return str(err)
    return ""


def read_nits(root: str, feature: str) -> list[tuple[str, dict]]:
    """-> every item of the feature's nits files as (id, item), the id `<file stem>#<index>`. A file that cannot be read or is not a list of objects raises NitsError naming it."""
    folder = nits_folder(root, feature)
    if not os.path.isdir(folder):
        return []
    found: list[tuple[str, dict]] = []
    for filename in sorted(os.listdir(folder)):
        if not filename.endswith(JSON_SUFFIX):
            continue
        path = os.path.join(folder, filename)
        try:
            with open(path, encoding="utf-8") as f:
                items = json.load(f)
        except (OSError, ValueError) as err:  # ValueError covers JSONDecodeError and UnicodeDecodeError
            raise NitsError(f"nits file {path} cannot be read: {err}") from err
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            raise NitsError(f"nits file {path} is not a list of finding objects")
        stem = filename[: -len(JSON_SUFFIX)]
        found.extend((f"{stem}#{index}", item) for index, item in enumerate(items))
    return found


def _report_id(item_id: str) -> str:
    """-> the report id of a nits item id `<phase name>-<report id>#<index>`: the text after the stem's last `-`."""
    return item_id.rsplit("#", 1)[0].rsplit("-", 1)[-1]


def _entry_texts(item: dict) -> tuple[str, str] | None:
    """-> the (problem, done) texts of the backlog entry of a nits item; None when it names no file or no wanted result,
    so that no check could prove it done."""
    file, text = str(item.get("file", "")).strip(), str(item.get("text", ""))
    wanted = re.search(BACKLOG_NIT_FIX_RE, text)
    if not file or wanted is None:
        return None
    problem = text[: wanted.start()].strip() or text
    return (
        fit_text(BACKLOG_NIT_PROBLEM.format(file=file, text=problem), BACKLOG_PROBLEM_MAX),
        fit_text(BACKLOG_NIT_DONE.format(file=file, fix=wanted[1]), BACKLOG_DONE_MAX),
    )


def file_feature_nits(root: str, feature: str, store: BacklogStore, settled: Collection[str] = ()) -> tuple[list[str], list[str]]:
    """File the nits items of the feature whose id is not in SETTLED through `store`: all small notes (severity nit) as ONE open entry, its detail the notes
    and its src their report ids; an older defect (severity inherited) as an entry of its own.
    -> (the filed texts, the ids of the items that name no file or no wanted result: these are not filed).
    A second call adds no second entry: add_or_extend extends the entry that has the same problem.
    A nits file that cannot be read, a store error or a refused entry is logged as a warning and the filing goes on: the items stay in the nits files."""
    try:
        items = [(item_id, item) for item_id, item in read_nits(root, feature) if item_id not in settled]
    except NitsError as err:
        logger.warning("feature %s: leftover nits not filed: %s", feature, err)
        return [], []
    texts = {item_id: found for item_id, item in items if (found := _entry_texts(item))}
    small = [item_id for item_id, item in items if item_id in texts and item.get("severity") == SEVERITY_NIT]
    filed = _file_notes(feature, store, {item_id: texts[item_id] for item_id in small})
    for item_id, (problem, done) in texts.items():
        if item_id not in small and _stored(store, _report_id(item_id), (BACKLOG_NIT_KIND, problem, done, (_report_id(item_id),))):
            filed.append(problem)
    return filed, [item_id for item_id, _ in items if item_id not in texts]


def _file_notes(feature: str, store: BacklogStore, notes: dict[str, tuple[str, str]]) -> list[str]:
    """File the small notes NOTES ({item id: (problem, done)}) as the one entry of the feature. -> their problem texts; [] when there is none or the
    store refused it."""
    if not notes:
        return []
    detail = fit_text("; ".join(dict.fromkeys(done for _, done in notes.values())), BACKLOG_DETAIL_MAX)
    problem = fit_text(BACKLOG_NOTES_PROBLEM.format(feature=feature), BACKLOG_PROBLEM_MAX)
    src = tuple(dict.fromkeys(map(_report_id, notes)))
    return [problem for problem, _ in notes.values()] if _stored(store, feature, (BACKLOG_NIT_KIND, problem, BACKLOG_NOTES_DONE, src, detail)) else []


def _stored(store: BacklogStore, name: str, entry: tuple) -> bool:
    """-> True when `store` took ENTRY (the arguments of add_or_extend); a refusal is logged with NAME."""
    try:
        store.add_or_extend(*entry)
    except (BacklogError, OSError) as err:
        logger.warning("backlog notes %s: nit not filed: %s", name, err)
        return False
    return True
