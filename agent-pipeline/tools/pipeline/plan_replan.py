"""`cs-plan replan`: move the plan files of one phase folder into its backup and write the lesson as a note, so the driver plans that phase again. The phase status stays as it is."""

import os

from . import plan_files as pf
from .configuration import PHASES_DIR, PLAN_FILE, PLAN_NOTES_FILE
from .plan_backup import backup_root_plan
from .plan_phases import parse_phase_rows
from .util import read_text, write_text


def replan_phase(feature_dir: str, phase: str, note: str) -> str | None:
    """Back up the plan files of phase `phase` (a `NN-name` folder or its name) and append `note` to its plan notes file; -> the backup folder, or None when the phase had no plan files. Raises PlanError for an unknown phase or an empty note."""
    rows = parse_phase_rows(read_text(os.path.join(feature_dir, PLAN_FILE)))
    row = pf.phase_ref(rows, phase)
    if row is None:
        raise pf.PlanError(f"unknown phase {phase}")
    text = note.strip()
    if not text:
        raise pf.PlanError(f"replan of phase {row['dir']} needs a note: give --note TEXT")
    phase_dir = os.path.join(feature_dir, PHASES_DIR, row["dir"])
    folder = backup_root_plan(phase_dir)
    notes = os.path.join(phase_dir, PLAN_NOTES_FILE)
    write_text(notes, read_text(notes) + f"- {text}\n")
    return folder


def cmd_replan(a) -> int:
    """`cs-plan replan` handler: prints the phase and where its plan files went."""
    folder = replan_phase(pf.feature_dir(a), a.phase, a.note)
    print(f"replanned phase {a.phase}" + (f"; plan files moved to {folder}" if folder else "; no plan files to move"))
    return 0
