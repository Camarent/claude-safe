"""Screenshot step of a UI task: run the `ui_shots_cmd` project setting into the output folder and end with a verdict line.

    python3 -I /root/.claude/tools/ui_shots.py --stage S [--dir .] [--out FOLDER]

`ui_shots_cmd` is split with shlex and run without a shell in the audit repo (`--repo`, default `--dir`); `{out}` in it is replaced by the output folder
(`ui_shots_dir` below the repo, else .work/<stage>/ui-shots). First output line `VERDICT: DONE|FAIL`.
"""

import argparse
import os
import shlex
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir

from pipeline.configuration import VERDICT_PREFIX, WORK_DIR, limit_text, project, tool_setting, workspace_of
from pipeline.configuration.defaults import UI_SHOTS_CMD_KEY, UI_SHOTS_DIR_DEFAULT, UI_SHOTS_DIR_KEY

OUT_PLACEHOLDER = "{out}"  # token in ui_shots_cmd replaced by the output folder
PNG_SUFFIX = ".png"  # the picture a screenshot run must leave in the output folder


def _parse_args(argv):
    """The ui_shots command line."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True)
    ap.add_argument("--dir", default=".")
    ap.add_argument("--repo", help="audit repo the command runs in (default: --dir)")
    ap.add_argument("--out", help="output folder (default: ui_shots_dir, else .work/<stage>/ui-shots)")
    return ap.parse_args(argv)


def _fail(text):
    """Print the FAIL verdict with its reason; -> exit code 1."""
    print(VERDICT_PREFIX + "FAIL\n" + text)
    return 1


def has_png(out, since):
    """True when the output folder OUT, or a folder under it, holds a .png file written at or after time SINCE.

    Older pictures (left by an earlier run) do not count: a run that wrote nothing must give FAIL."""
    return any(f.endswith(PNG_SUFFIX) and os.path.getmtime(os.path.join(root, f)) >= since for root, _, files in os.walk(out) for f in files)


def run_shots(cmd, out, cwd, workspace=None):
    """Run the split command CMD with `{out}` set to OUT, in the folder CWD (the audit repo: a relative command finds its files
    there), no shell, within the time limit of WORKSPACE (None = the one CWD is in); -> (ok, text of the output tail)."""
    limit = tool_setting("LONG_CMD_TIMEOUT_S", workspace or workspace_of(cwd))
    try:
        argv = [part.replace(OUT_PLACEHOLDER, out) for part in shlex.split(cmd)]
        os.makedirs(out, exist_ok=True)
        r = subprocess.run(argv, capture_output=True, text=True, timeout=limit, check=False, env=os.environ.copy(), cwd=cwd)
    except subprocess.TimeoutExpired as e:
        return False, f"{e}: {limit_text('LONG_CMD_TIMEOUT_S', limit)}"
    except (ValueError, OSError) as e:  # bad quoting or missing binary: a failed run, not a crash
        return False, str(e)
    return r.returncode == 0, (r.stdout + r.stderr).strip()[-600:]


def main(argv=None):
    a = _parse_args(argv)
    d = os.path.abspath(a.dir)
    cfg = project(d)
    cmd = cfg.get(UI_SHOTS_CMD_KEY)
    if not cmd:
        return _fail(f"no {UI_SHOTS_CMD_KEY} set in pipeline.json: no screenshot command to run")
    default_out = os.path.join(d, WORK_DIR, a.stage, UI_SHOTS_DIR_DEFAULT)
    out = os.path.abspath(a.out or (os.path.join(d, cfg[UI_SHOTS_DIR_KEY]) if cfg.get(UI_SHOTS_DIR_KEY) else default_out))
    repo = os.path.abspath(a.repo or d)
    started = time.time()
    ok, text = run_shots(cmd, out, repo, d)
    if not ok:
        return _fail("ui shots command failed: " + text)
    if not has_png(out, started):
        return _fail(f"ui shots command wrote no {PNG_SUFFIX} into {os.path.relpath(out, d)}: a changed UI has no picture")
    print(f"{VERDICT_PREFIX}DONE\nshots in {os.path.relpath(out, d)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
