"""Publish steps after the release merge: republish briefs, publish the artifacts, cleanup the stage branch, push master."""

import os
import re
import shlex

from . import pr_mode
from .briefs import tail
from .briefs_text import UNVERIFIED_RULE
from .configuration import (
    BLOCKED,
    CLEANUP_STEP,
    DONE,
    FAIL,
    MODEL_HAIKU,
    PASS,
    PUBLISH_BUILD,
    PUBLISH_CWD,
    PUBLISH_FILES,
    PUBLISH_KEY,
    PUBLISH_OUT,
    PUBLISH_PAGE,
    PUSH_MASTER_FILE,
    PUSH_MASTER_STEP,
    SCRATCH_DIR,
    TASKS_FILE,
    WORK_DIR,
    allowed,
    tool_cmd,
)
from .configuration.verdicts import OPS, PUBLISHER
from .phases_test import serve_stop_step
from .steps_phase import ops_as_script, step


def push_master(c):
    a, flags, stage = c.a, c.flags, c.stage
    if (
        flags["push"] and flags["merge"] and (pr_mode.direct_flow(a) or not pr_mode.derived(a)) and pr_mode.has_origin(a)
    ):  # with the PR flow the squash lands on origin through GitHub (a protected branch is never pushed directly); a repo without `origin` has nothing to push
        rel = c.cfg["branch_release"]
        yield [
            ops_as_script(
                a,
                c.cfg,
                step(
                    PUSH_MASTER_STEP,
                    "ops",
                    MODEL_HAIKU,
                    f"Stage {stage}: after the release into `{rel}`, push the release branch in each repo that was merged: `git -C <repo> -c credential.helper='!gh auth git-credential' push origin {rel}` (a nested repo: its own release branch, the one the stage branch was squashed into). "
                    f"Write .work/{stage}/{PUSH_MASTER_FILE}: first line `VERDICT: DONE|FAIL`, then one line per repo (pushed / local-only / error). A repo with no `origin` remote (`git remote` empty) is local-only: report it as such, never FAIL."
                    + tail(a, "{rid}", allowed(DONE, FAIL), "the failing repo and error", OPS),
                    {DONE},
                    None,
                    "after the release merge: push the release branch",
                ),
                "push",
            )
        ]


_REPUBLISH_HEAD = (
    "Stage {stage}: read the `PUBLISH:` line in .work/{stage}/" + TASKS_FILE + " and republish each listed artifact (read the live artifact first). "
)
_REPUBLISH_RECIPE = (
    "URL {url} has a build recipe: run `{build}` in `{cwd}` (its scratch dir is `{out_dir}`). "
    "Then read the live artifact to learn its layout. "
    "Then publish `{page}`{files} to that URL in place: never create a new artifact, omit the icon, keep the capabilities. "
)
_REPUBLISH_FILES = " plus these files ({pairs}; paths relative to `{cwd}`)"
_REPUBLISH_NO_RECIPE = "A URL with no `publish` entry in pipeline.json: no build recipe configured, report FAIL if the page cannot be built. "


def _republish_brief(a, stage, pub_line, entries):
    """-> the republish brief: the base text, then per URL of the PUBLISH line with a `publish` entry its build recipe, then the no-recipe rule."""
    out_dir = os.path.join(os.path.abspath(a.dir), WORK_DIR, stage, SCRATCH_DIR)
    text = _REPUBLISH_HEAD.replace("{stage}", str(stage))
    listed = set(re.split(r"[\s,;]+", pub_line))  # whole URLs: one URL that prefixes another must not match both
    for url, e in entries.items():
        if url not in listed:
            continue
        cwd = os.path.normpath(os.path.join(os.path.abspath(a.dir), e[PUBLISH_CWD]))
        pairs = ", ".join(f"`{pub}` from `{src.replace(PUBLISH_OUT, out_dir)}`" for pub, src in e[PUBLISH_FILES].items())
        text += _REPUBLISH_RECIPE.format(
            url=url,
            build=e[PUBLISH_BUILD].replace(PUBLISH_OUT, shlex.quote(out_dir)),
            cwd=cwd,
            out_dir=out_dir,
            page=e[PUBLISH_PAGE].replace(PUBLISH_OUT, out_dir),
            files=_REPUBLISH_FILES.format(pairs=pairs, cwd=cwd) if pairs else "",
        )
    return text + _REPUBLISH_NO_RECIPE


def publish_steps(c):
    a, flags, stage = c.a, c.flags, c.stage
    if c.pub:
        yield [
            step(
                "republish",
                "publisher",
                MODEL_HAIKU,
                _republish_brief(a, stage, c.pub_line, c.cfg[PUBLISH_KEY])
                + f"Write .work/{stage}/republish.md: first line `VERDICT: DONE|FAIL`."
                + tail(a, "{rid}", allowed(DONE, FAIL), "the artifact that failed", PUBLISHER),
                {DONE},
                None,
                "after push: republish artifacts",
            )
        ]
    if flags["index"]:
        yield [
            step(
                "index-refresh",
                "script",
                None,
                f"{tool_cmd('index_step.py')} --dir {shlex.quote(os.path.abspath(a.dir))}",
                {DONE, FAIL},
                None,
                "after merge/publish: refresh the code index (a failure is only a warning in the retro)",
            )
        ]
    if flags["ui"] and c.pub and flags["live"]:
        yield [
            step(
                "live-check",
                "web-tester",
                MODEL_HAIKU,
                f"Stage {stage}: open each URL of the `PUBLISH:` line in .work/{stage}/{TASKS_FILE} and run the smoke list in .work/{stage}/live-check.md (what to open, what must show). "
                f"VERDICT: PASS = every item shows as listed; FAIL = any item differs (name it)."
                + UNVERIFIED_RULE
                + tail(a, "{rid}", allowed(PASS, FAIL, BLOCKED), "the failed items"),
                {DONE, PASS},
                None,
                "after publish: live pages match the smoke list",
            )
        ]
        yield [serve_stop_step(a, "live-check-stop")]


def cleanup_step(c):
    a, stage = c.a, c.stage
    if c.flags["clean"]:
        yield [
            ops_as_script(
                a,
                c.cfg,
                step(
                    CLEANUP_STEP,
                    "ops",
                    MODEL_HAIKU,
                    f"Stage {stage}: runs last, after publish. First run `{tool_cmd('wt.py')} clean --stage {stage} --dir {os.path.abspath(a.dir)}` (removes leftover job worktrees and branches; skip when pipeline.json has no `worktrees`). In {os.path.abspath(a.dir)}/.work/{stage}/ delete the finished plan and task files: task-*.md (including task-N-list.md and any other task-*-*.md), reports/report-a*.md except your own reports/report-{{rid}}.md and every report whose first line is a BLOCKED, FAIL or ESCALATE verdict (the retro reads them), leads/ (all files), and scratch lists the tasks created. KEEP {TASKS_FILE} (the stage index), orch.jsonl and every other file. Delete nothing outside .work/{stage}/ and never touch another stage's folder. "
                    f"Write .work/{stage}/cleanup.md: first line `VERDICT: DONE|FAIL`, then `deleted N files` and the kept file names."
                    + tail(a, "{rid}", allowed(DONE, FAIL), "the file that could not be deleted", OPS),
                    {DONE, FAIL},
                    None,
                    "after publish: remove finished task and plan files (a failure is only a warning)",
                ),
                CLEANUP_STEP,
            )
        ]
