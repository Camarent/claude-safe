"""Nits store: the nit and inherited findings of each review report, one JSON file per report in the feature's nits folder."""

import json
import os

from .configuration import NITS_DIR, PHASES_DIR, SEVERITY_INHERITED, SEVERITY_NIT, WORK_DIR
from .util import write_text

KEPT_SEVERITIES = (SEVERITY_NIT, SEVERITY_INHERITED)  # the findings the store keeps; the others stay in the report
JSON_SUFFIX = ".json"


class NitsError(ValueError):
    """A nits file cannot be read: its path and the reason are in the message."""


def split_stage(stage: str) -> tuple[str, str]:
    """-> (feature, name): a phase stage `FEATURE/phases/NN` gives its feature and its phase folder name; a plain stage is its own feature and name."""
    feature, sep, phase = stage.partition(f"/{PHASES_DIR}/")
    return (feature, phase) if sep else (stage, stage)


def nits_folder(root: str, feature: str) -> str:
    """-> the nits folder of a feature inside the work folder of the workspace `root`."""
    return os.path.join(root, WORK_DIR, feature, NITS_DIR)


def write_nits(root: str, stage: str, report_id: str, findings: list[dict]) -> str | None:
    """Write the nit and inherited findings of one report (area kept) to its file, overwriting an earlier write of the same report. -> the file path, or None when the report has no such finding: no file is written, and an earlier file of the report is removed."""
    feature, name = split_stage(stage)
    path = os.path.join(nits_folder(root, feature), f"{name}-{report_id}{JSON_SUFFIX}")
    kept = [dict(f) for f in findings if f.get("severity") in KEPT_SEVERITIES]
    if not kept:
        if os.path.exists(path):
            os.remove(path)
        return None
    write_text(path, json.dumps(kept, indent=2, ensure_ascii=False) + "\n")
    return path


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
