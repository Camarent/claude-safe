"""Web-test brief text: the serve folder, the build and UX-flow notes, the HEAD note and the web-tester prompt."""

import os
import shlex

from . import gitx
from .briefs import tail
from .briefs_text import UNVERIFIED_RULE
from .configuration import SCRATCH_DIR, SERVE_DIR_NAME, TASKS_FILE, WORK_DIR, project
from .util import read_text
from .ux_flows import flows_rel, variables
from .verdicts import ROLES


def serve_dir(a) -> str:
    """The stage's servectl state dir (pid files, logs) under its scratchpad: the web-tester passes it to servectl, the driver stops from it."""
    return os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage, SCRATCH_DIR, SERVE_DIR_NAME)


def webtest_build_note(cfg) -> str:
    """Brief text for pipeline.json `webtest_build` (empty when unset): build fresh first so a stale build is never tested."""
    cmd = cfg.get("webtest_build")
    if not cmd:
        return ""
    return (
        f" First run `{cmd}` on this branch checkout and serve only that fresh build, never an older build output; put the checked-out commit (`git "
        f"rev-parse --short HEAD`) in your report."
    )


def head_note(a) -> str:
    """Brief text: the branch HEAD sha (read through gitx) and the rule to put it as a `HEAD: <sha>` line under the VERDICT line; a note saying so when git cannot
    read HEAD."""
    sha = gitx.try_text(os.path.abspath(a.dir), "rev-parse", "HEAD").strip()
    if not sha:
        return " The branch HEAD could not be read: say so in your report and write no HEAD line."
    return f" The branch HEAD is {sha}: put the line `HEAD: {sha}` right under the VERDICT line of your report."


def ux_flows_note(a, cfg) -> str:
    """Brief text for pipeline.json `ux_flows` (empty when unset): the project's named flows (path filled from the stage's UX-VARS), with the rule to run those
    that cover the changed files and to report the changed UI files no flow covers."""
    path = flows_rel(cfg, variables(read_text(os.path.join(a.dir, WORK_DIR, a.stage, TASKS_FILE))))
    if not path:
        return ""
    return (
        f" The project's named UI flows are in `{path}` (under the repo root; JSON list of {{name, actions, covers}}; `covers` are globs of the UI "
        f"source files a flow shows; format in ux_shots.js)."
        " Run every flow whose `covers` match a UI file the stage changed (and every flow when none match). A changed UI file that no flow covers is "
        "UNVERIFIED: name it and the flow to add."
    )


def webtest_prompt(a, task, rid) -> str:
    """The brief of a `Type: webtest` task for the web-tester agent: the task file is the checklist, the report file it names is the deliverable."""
    t = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage, f"{task['id']}.md")
    return (
        f"Stage {a.stage}: run the browser check of the task in {t} (read it there; index {WORK_DIR}/{a.stage}/{TASKS_FILE}). Do its Goal and Steps; write the "
        f"report file the task names."
        f" Serve only with servectl and this state dir: `--state-dir {shlex.quote(serve_dir(a))}`."
        + webtest_build_note(project(getattr(a, "dir", ".")))
        + head_note(a)
        + UNVERIFIED_RULE
        + tail(a, rid, "|".join(ROLES["web-tester"][0]), "your full report")
    )
