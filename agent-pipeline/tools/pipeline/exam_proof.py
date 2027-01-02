"""What the report of one look has to show before it counts for its entry: the scenarios that ran, each with its command, and that one of them went through
what the entry changed. And what a second report on the same look may say after the first.

LIMIT: no script runs the commands of a clean report again, and none compares them with what the session did. A session that makes up a scenario, a command
and a file of the pack passes."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from .configuration import BLOCKED, CLEAN, FIXES
from .configuration.entry_flow import ENTRY_ID_PATTERN, EXAM_FIX_DIFF_FILE, EXAM_LATER_SUFFIXES, EXAM_NOT_CHECKED
from .configuration.exam_batches import EXAM_COVERS_SHOWN, EXAM_LOOKS_KEY, SCENARIO_COVERS, SCENARIO_DOES, SCENARIO_RAN, SCENARIOS_KEY
from .configuration.status_marks import FINDING_ID_KEY, MARK_EXAMINATION
from .configuration.verdicts import EXAMINER, NOT_CHECKED
from .exam_pack import read_packs
from .exam_tasks import files_in
from .examiner import blocking_findings, judge
from .feature_entries import entry_of_step
from .util import read_text, work_path
from .verdicts import status_block, verdict

SCENARIOS_SHAPE = (  # the part of the brief on this field
    f' A CLEAN report needs "{SCENARIOS_KEY}" in "{MARK_EXAMINATION}", one object per scenario you ran for this entry: {{"{SCENARIO_DOES}": "<input, expected, '
    f'actual>", "{SCENARIO_RAN}": "<the command>", "{SCENARIO_COVERS}": ["<changed file, or changed function, it went through>"]}}. The command refuses a '
    "clean report none of whose scenarios covers a file or function that the tasks of the entry changed."
)
_RANK = {CLEAN: 0, NOT_CHECKED: 1, BLOCKED: 2, FIXES: 3}  # how bad a judged report is


@dataclass(frozen=True, slots=True)
class Ground:
    """What a script knows an entry changed: its files and functions; both empty when it knows nothing."""

    files: frozenset[str]
    functions: frozenset[str]

    def holds(self, text: str) -> bool:
        """-> True when TEXT names one of the files, by its whole path or the end of it, or one of the functions."""
        words = {word.strip(".") for word in re.findall(r"[\w./@+-]+", text)}
        return not words.isdisjoint(self.functions) or any(
            f"/{name}".endswith(f"/{word}") or word.endswith(f"/{name}") for name in self.files for word in words if word
        )


def ground_of(stage_dir: str, look: str) -> Ground:
    """-> what the entry of LOOK changed: by its pack, and for a later look by the diff of the fix round too."""
    entry = entry_of_step(look)
    row = read_packs(stage_dir).get(entry, {})
    fixes = files_in(read_text(work_path(stage_dir, EXAM_FIX_DIFF_FILE.format(entry=entry)))) if look.endswith(EXAM_LATER_SUFFIXES) else []
    return Ground(frozenset([*row.get("files", []), *fixes]), frozenset(row.get("functions", [])))


def judged(text: str) -> str:
    """-> the verdict the driver takes from the report TEXT of a look."""
    return judge(text, *verdict(EXAMINER, text)).verdict


def _well_formed(row: Any) -> bool:
    """-> True when ROW is a scenario with a text, a command and a list of what it covers."""
    if not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key].strip() for key in (SCENARIO_DOES, SCENARIO_RAN)):
        return False
    covers = row.get(SCENARIO_COVERS)
    return isinstance(covers, list) and bool(covers) and all(isinstance(text, str) for text in covers)


def _scenarios_fault(exam: dict, ground: Ground) -> str:
    """-> why the scenarios of examination EXAM prove nothing about an entry that changed GROUND; "" when they do."""
    rows = exam.get(SCENARIOS_KEY)
    if not isinstance(rows, list) or not rows or not all(map(_well_formed, rows)):
        return (
            f'{CLEAN} needs "{SCENARIOS_KEY}" in {MARK_EXAMINATION}: a list with one object per scenario that ran, each with the texts "{SCENARIO_DOES}" and '
            f'"{SCENARIO_RAN}" (the command) and the list "{SCENARIO_COVERS}"'
        )
    known = [*sorted(ground.files), *sorted(ground.functions)]
    if not known or any(ground.holds(text) for row in rows for text in row[SCENARIO_COVERS]):
        return ""
    names = ", ".join(known[:EXAM_COVERS_SHOWN]) + (f" and {len(known) - EXAM_COVERS_SHOWN} more" if len(known) > EXAM_COVERS_SHOWN else "")
    return f'no scenario covers what the tasks of this entry changed. "{SCENARIO_COVERS}" names a changed file or function: {names}'


def fault(stage_dir: str, look: str, group: Iterable[str], text: str) -> str:
    """-> why report TEXT does not count for LOOK, which its session held with the other looks of GROUP; "" when it does. One that names another entry of the
    group and not its own is about that one. A clean one needs its scenarios; where nothing could run, there are none to show."""
    own, others = entry_of_step(look), {entry_of_step(other) for other in group} - {entry_of_step(look)}
    named = set(re.findall(ENTRY_ID_PATTERN, text))
    if own not in named and (wrong := sorted(named & others)):
        return f"the report names {', '.join(wrong)} and never {own}: is it about {own}? Name the entry it judges"
    exam = (status_block(text) or {}).get(MARK_EXAMINATION)
    if judged(text) not in (CLEAN, NOT_CHECKED) or not isinstance(exam, dict) or str(exam.get("status")).strip().lower() == EXAM_NOT_CHECKED:
        return ""
    return _scenarios_fault(exam, ground_of(stage_dir, look))


def softer(before: str, after: str) -> str:
    """-> why report AFTER may not take the place of report BEFORE on the same look in the same session; "" when it may: it is as bad or worse, and holds each
    blocking finding of the first."""
    was, now = judged(before), judged(after)
    if _RANK[now] < _RANK[was]:
        return f"this session already reported {was} on the entry, and {now} may not take its place. The report stands: go on with the next entry"
    lost = {f[FINDING_ID_KEY] for f in blocking_findings(before)} - {f[FINDING_ID_KEY] for f in blocking_findings(after)}
    return f"the first report on the entry has the finding(s) {', '.join(sorted(lost))}: a second one keeps them" if lost else ""


def group_of(evs: Sequence[dict], look: str) -> dict:
    """-> the looks of the newest session that held LOOK, by its dispatch event; {} when none did."""
    return next((e[EXAM_LOOKS_KEY] for e in reversed(evs) if look in (e.get(EXAM_LOOKS_KEY) or {})), {})
