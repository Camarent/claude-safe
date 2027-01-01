"""The proof scripts of an examiner: one per blocking finding, in a folder of the stage that no cleanup takes, run again after the fixes without a model.

A script says what it saw twice: by its exit code and by a line (`FAULT: ...` with 1, `GONE: ...` with 0). Both must agree. A script that crashes exits 1
in many languages, so a code alone would read a moved function as the old fault."""

import glob
import os
import shlex
from dataclasses import dataclass

from .configuration import SCRATCH_DIR, WORK_DIR, project, repo_dir
from .configuration.entry_flow import (
    EXAM_SCRIPT_GONE,
    EXAM_SCRIPT_RULE,
    EXAM_SCRIPT_SAYS_MAX,
    EXAM_SCRIPT_THERE,
    EXAM_SCRIPT_TIMEOUT_S,
    EXAM_SCRIPTS_DIR,
    RERUN_FIXED,
    RERUN_NOT_RUN,
    RERUN_THERE,
)
from .feature_entries import entry_of_step
from .plan_dryrun import run_timed

SHEBANG = "#!"
_SAYS = {0: (EXAM_SCRIPT_GONE, RERUN_FIXED), 1: (EXAM_SCRIPT_THERE, RERUN_THERE)}  # exit code -> (the line that goes with it, what both say)


@dataclass(frozen=True, slots=True)
class Shown:
    """What one run of a script showed: one of RERUN_FIXED, RERUN_THERE and RERUN_NOT_RUN, and its own line or the reason."""

    state: str
    said: str


def scripts_folder(stage_dir: str, entry: str) -> str:
    """-> the folder of the scripts of ENTRY in STAGE_DIR."""
    return os.path.join(stage_dir, EXAM_SCRIPTS_DIR, entry)


def rule(stage_dir: str, entry: str) -> str:
    """-> the brief text that asks an examiner of ENTRY for its scripts."""
    return EXAM_SCRIPT_RULE.format(folder=scripts_folder(stage_dir, entry), seconds=EXAM_SCRIPT_TIMEOUT_S)


def script_of(stage_dir: str, entry: str, finding: str) -> str:
    """-> the script of the finding FINDING of ENTRY, "" when there is none or more than one."""
    folder = glob.escape(scripts_folder(stage_dir, entry))
    found = [path for path in glob.glob(os.path.join(folder, glob.escape(finding) + ".*")) if os.path.isfile(path) and not os.path.islink(path)]
    return found[0] if len(found) == 1 else ""


def _command(path: str) -> str:
    """-> the shell command of the script PATH, by its shebang; ValueError when it has none."""
    with open(path, encoding="utf-8", errors="replace") as f:
        head = f.readline()
    words = shlex.split(head.removeprefix(SHEBANG)) if head.startswith(SHEBANG) else []
    if not words:
        raise ValueError("its first line is no shebang")
    return shlex.join([*words, path])


def run(path: str, root: str, stage_dir: str) -> Shown:
    """Run the script PATH in the repo of the project ROOT, its temp files in the scratch folder of STAGE_DIR. -> what it showed."""
    if not path:
        return Shown(RERUN_NOT_RUN, "no script")
    scratch = os.path.join(stage_dir, SCRATCH_DIR)
    os.makedirs(scratch, exist_ok=True)
    try:
        command = _command(path)
    except (OSError, ValueError) as err:
        return Shown(RERUN_NOT_RUN, str(err))
    code, out = run_timed(os.path.abspath(repo_dir(root, project(root))), command, {"TMPDIR": scratch}, EXAM_SCRIPT_TIMEOUT_S)
    mark, state = _SAYS.get(code, ("", RERUN_NOT_RUN))
    said = next((line.strip() for line in reversed(out.splitlines()) if mark and line.strip().startswith(mark)), "")
    if said:
        return Shown(state, said[:EXAM_SCRIPT_SAYS_MAX])
    tail = " ".join(out.split())[-EXAM_SCRIPT_SAYS_MAX:]
    return Shown(RERUN_NOT_RUN, f"exit {code}{f' without a line `{mark}`' if mark else ''}: {tail}")


def unproved(report: str, step: str, findings: list[dict]) -> str:
    """-> why the FIXES report at path REPORT of examiner STEP is refused: a blocking finding of FINDINGS has no script, or its script does not show the fault
    now; "" when each does."""
    root, _, rest = os.path.abspath(report).rpartition(f"{os.sep}{WORK_DIR}{os.sep}")
    stage_dir, entry = os.path.join(root, WORK_DIR, os.path.dirname(os.path.dirname(rest))), entry_of_step(step)
    faults = []
    for finding in findings:
        path = script_of(stage_dir, entry, finding["id"])
        if not path:
            faults.append(f"{finding['id']} needs one script `{scripts_folder(stage_dir, entry)}/{finding['id']}.<extension>` that shows the fault")
        elif (shown := run(path, root, stage_dir)).state != RERUN_THERE:
            faults.append(
                f"{path} does not show the fault of {finding['id']} now ({shown.state}: {shown.said}): it must print `{EXAM_SCRIPT_THERE} ...` and exit 1"
            )
    return "; ".join(faults)
