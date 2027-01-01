"""The proof scripts of an examiner: one per blocking finding, in a folder of the stage that no cleanup takes, run again after the fixes without a model.

A script says what it saw twice: by its exit code and by a line (`FAULT: ...` with 1, `GONE: ...` with 0). Both must agree. A script that crashes exits 1
in many languages, so a code alone would read a moved function as the old fault.

A model wrote the script and the driver runs it outside the session's guard. So it gets an environment of four names and a temp folder of its own, its
processes end with it, and the rerun takes only the very file that `cs-report write` saw prove its finding (its hash is in the report). Where the host
starts a sandbox it runs in one (agent_sandbox.read_only_words): it changes nothing but its temp folder and sees no network, no home and no other process.
Elsewhere it runs without, and the report of the step says so (unboxed_note)."""

import contextlib
import glob
import hashlib
import os
import shlex
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from .agent_sandbox import Box, read_only_words
from .configuration import GATE_TIMEOUT_S, SCRATCH_DIR, TEST_DRAIN_S, TEST_TIMEOUT_EXIT, WORK_DIR, project, repo_dir
from .configuration.entry_flow import (
    EXAM_NOT_CHECKED,
    EXAM_SCRIPT_ENV,
    EXAM_SCRIPT_GONE,
    EXAM_SCRIPT_LANG,
    EXAM_SCRIPT_OUTPUT_MAX,
    EXAM_SCRIPT_RULE,
    EXAM_SCRIPT_SAYS_MAX,
    EXAM_SCRIPT_SHA_KEY,
    EXAM_SCRIPT_THERE,
    EXAM_SCRIPTS_DIR,
    EXAM_UNBOXED_NOTE,
    RERUN_DIFFERS,
    RERUN_FIXED,
    RERUN_NOT_RUN,
    RERUN_THERE,
    UNCHECKED_KEY,
)
from .configuration.sandbox import SANDBOX_TMP_DIR
from .feature_entries import entry_of_step
from .sandbox_host import BOXED, host

SHEBANG = "#!"
_SAYS = {0: (EXAM_SCRIPT_GONE, RERUN_FIXED), 1: (EXAM_SCRIPT_THERE, RERUN_THERE)}  # exit code -> (the line that goes with it, what both say)
_READ_BYTES = 65536


@dataclass(frozen=True, slots=True)
class Shown:
    """What a script showed: one of RERUN_FIXED, RERUN_THERE, RERUN_DIFFERS and RERUN_NOT_RUN, and its own line or the reason."""

    state: str
    said: str


def scripts_folder(stage_dir: str, entry: str) -> str:
    """-> the folder of the scripts of ENTRY in STAGE_DIR."""
    return os.path.join(stage_dir, EXAM_SCRIPTS_DIR, entry)


def rule(stage_dir: str, entry: str) -> str:
    """-> the brief text that asks an examiner of ENTRY for its scripts."""
    return EXAM_SCRIPT_RULE.format(folder=scripts_folder(stage_dir, entry), seconds=GATE_TIMEOUT_S)


def script_of(stage_dir: str, entry: str, finding: str) -> tuple[str, str]:
    """-> (the script of the finding FINDING of ENTRY, ""), or ("", why there is none to run). The name without its extension is the id: `E1.1.sh` is no
    script of `E1`. A link in place of the script or of one of its folders is refused."""
    folder = scripts_folder(stage_dir, entry)
    if os.path.realpath(folder) != os.path.join(os.path.realpath(stage_dir), EXAM_SCRIPTS_DIR, entry):
        return "", f"{folder} is reached through a link: it must be a folder of its own"
    found = [p for p in sorted(glob.glob(os.path.join(glob.escape(folder), "*"))) if Path(p).stem == finding and Path(p).suffix and not os.path.isdir(p)]
    if not found:
        return "", f"{finding} needs one script `{folder}/{finding}.<extension>` that shows the fault"
    if len(found) > 1:
        names = ", ".join(map(os.path.basename, found))
        return "", f"{finding} has {len(found)} files in {folder}: {names}. Keep the one script that shows the fault; move each helper into a subfolder"
    return ("", f"{found[0]} is a link: put the script itself there") if os.path.islink(found[0]) else (found[0], "")


def _command(path: str) -> list[str]:
    """-> the command of the script PATH, by its shebang; ValueError when it has none."""
    with open(path, encoding="utf-8", errors="replace") as f:
        head = f.readline(_READ_BYTES)
    words = shlex.split(head.removeprefix(SHEBANG)) if head.startswith(SHEBANG) else []
    if not words:
        raise ValueError("its first line is no shebang")
    return [*words, path]


def _environment(tmp: str) -> dict[str, str]:
    """-> the whole environment of a script whose temp folder is TMP: no token, key or pipeline variable of this process is in it."""
    return {"LANG": EXAM_SCRIPT_LANG, **{name: os.environ[name] for name in EXAM_SCRIPT_ENV if name in os.environ}, "TMPDIR": tmp}


def _keep_tail(pipe: IO[bytes] | None, kept: bytearray) -> None:
    """Read PIPE to its end and keep the last EXAM_SCRIPT_OUTPUT_MAX bytes of it in KEPT."""
    while pipe and (chunk := os.read(pipe.fileno(), _READ_BYTES)):
        kept += chunk
        del kept[:-EXAM_SCRIPT_OUTPUT_MAX]


def _end(pid: int, tmp: str) -> None:
    """Kill the process group PID and each process that left it: one that still has the temp folder TMP of the run in its environment."""
    with contextlib.suppress(ProcessLookupError, PermissionError):  # the group already ended
        os.killpg(pid, signal.SIGKILL)
    mark = f"TMPDIR={tmp}".encode()
    for path in glob.glob("/proc/[0-9]*/environ"):
        with contextlib.suppress(OSError):  # it ended, or it is another user's
            if mark in Path(path).read_bytes().split(b"\0"):
                os.kill(int(path.split("/")[2]), signal.SIGKILL)


def unboxed_note() -> str:
    """-> the line that says that scripts run without a sandbox here, and why; "" when they run in one."""
    return "" if host().state == BOXED else EXAM_UNBOXED_NOTE.format(why=host().why)


def _start(command: list[str], root: str, cwd: str, tmp: str) -> tuple[list[str], dict[str, str]]:
    """-> (the command line, the environment) that run the script COMMAND of the project ROOT in CWD with the temp folder TMP, in the sandbox where the host
    starts one."""
    if host().state != BOXED:
        return command, _environment(tmp)
    env, scratch = _environment(SANDBOX_TMP_DIR), os.path.join(tmp, "tmp")
    os.mkdir(scratch)
    box = Box(
        cmd=command, worktree=cwd, scratch=scratch, outdir="", home=os.path.expanduser("~"), read_dirs=(os.path.join(root, WORK_DIR),), path=env.get("PATH", "")
    )
    return [*read_only_words(box, tmp), *command], env


def _run(start: tuple[list[str], dict[str, str]], cwd: str, tmp: str, seconds: float) -> tuple[int, str]:
    """-> (exit code, the end of the output) of START (_start) in CWD with the temp folder TMP. Nothing it started runs on, also after a normal exit."""
    kept = bytearray()
    with subprocess.Popen(
        start[0], cwd=cwd, env=start[1], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True
    ) as proc:
        reader = threading.Thread(target=_keep_tail, args=(proc.stdout, kept), daemon=True)
        reader.start()
        try:
            code = proc.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            code = TEST_TIMEOUT_EXIT
        finally:
            _end(proc.pid, tmp)
            reader.join(TEST_DRAIN_S)
    late = f"\ntimed out after {seconds:.0f} s" if code == TEST_TIMEOUT_EXIT else ""
    return code, bytes(kept).decode("utf-8", errors="replace") + late


def run(path: str, root: str, stage_dir: str, until: float | None = None) -> Shown:
    """Run the script PATH in the repo of the project ROOT, with a temp folder of its own in the scratch folder of STAGE_DIR, for GATE_TIMEOUT_S at most and
    not past the moment UNTIL (time.monotonic). -> what it showed."""
    seconds = min(GATE_TIMEOUT_S, until - time.monotonic()) if until is not None else GATE_TIMEOUT_S
    if seconds <= 0:
        return Shown(RERUN_NOT_RUN, "no time was left for it: the scripts before it took all")
    scratch = os.path.join(stage_dir, SCRATCH_DIR)
    os.makedirs(scratch, exist_ok=True)
    try:
        command, cwd = _command(os.path.abspath(path)), os.path.abspath(repo_dir(root, project(root)))
        with tempfile.TemporaryDirectory(prefix="exam-", dir=scratch, ignore_cleanup_errors=True) as tmp:
            code, out = _run(_start(command, os.path.abspath(root), cwd, tmp), cwd, tmp, seconds)
    except (OSError, ValueError) as err:
        return Shown(RERUN_NOT_RUN, str(err))
    mark, state = _SAYS.get(code, ("", RERUN_NOT_RUN))
    said = next((line.strip() for line in reversed(out.splitlines()) if mark and line.strip().startswith(mark)), "")
    if said:
        return Shown(state, said[:EXAM_SCRIPT_SAYS_MAX])
    tail = " ".join(out.split())[-EXAM_SCRIPT_SAYS_MAX:]
    return Shown(RERUN_NOT_RUN, f"exit {code}{f' without a line `{mark}`' if mark else ''}: {tail}")


def _sha(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_again(stage_dir: str, entry: str, finding: dict, root: str, until: float) -> Shown:
    """Run the script of FINDING (of a kept report on ENTRY) on the code as it is now. Only the file whose hash stands in the report runs. One that still
    shows the fault runs twice, as that alone would block without a model. -> what it showed."""
    path, why = script_of(stage_dir, entry, finding["id"])
    if why:
        return Shown(RERUN_NOT_RUN, why)
    if _sha(path) != finding.get(EXAM_SCRIPT_SHA_KEY):
        return Shown(RERUN_NOT_RUN, "the script is not the one that the report command saw prove the finding")
    first = run(path, root, stage_dir, until)
    if first.state != RERUN_THERE:
        return first
    second = run(path, root, stage_dir, until)
    return first if second.state == RERUN_THERE else Shown(RERUN_DIFFERS, f"first {first.state}: {first.said}; then {second.state}: {second.said}")


def prove(report: str, step: str, findings: list[dict]) -> tuple[dict[str, str], str]:
    """Run the script of each blocking finding of FINDINGS, for the FIXES report at path REPORT of examiner STEP. All share GATE_TIMEOUT_S: they run inside
    one tool call. -> ({finding id: hash of its script}, why the report is refused, "" when each script shows its fault now)."""
    root, _, rest = os.path.abspath(report).rpartition(f"{os.sep}{WORK_DIR}{os.sep}")
    stage_dir, entry = os.path.join(root, WORK_DIR, os.path.dirname(os.path.dirname(rest))), entry_of_step(step)
    until = time.monotonic() + GATE_TIMEOUT_S
    faults, hashes = [], {}
    for finding in findings:
        path, why = script_of(stage_dir, entry, finding["id"])
        if not why:
            hashes[finding["id"]] = _sha(path)
            shown = run(path, root, stage_dir, until)
            if shown.state != RERUN_THERE:
                why = f"{path} does not show the fault of {finding['id']} now ({shown.state}: {shown.said}): it must print `{EXAM_SCRIPT_THERE} ...` and exit 1"
            elif _sha(path) != hashes[finding["id"]]:
                why = f"{path} changed while it ran: a script may not write itself"
        if why:
            faults.append(why)
    way_out = (
        f". When no script can show a fault here (all scripts of a report together have {GATE_TIMEOUT_S} s), take it out of the findings and put its scenario "
        f'in "{UNCHECKED_KEY}" as `{EXAM_NOT_CHECKED}`, with the reason; a second look tries it again'
    )
    return hashes, "; ".join(faults) + way_out if faults else ""
