"""The steps after the release merge: push the release branch, publish the targets the plan names, refresh the index, clean up the stage."""

import os
import shlex

from . import pr_mode
from .briefs_text import UNVERIFIED_RULE, tail
from .configuration import (
    BLOCKED,
    CLEANUP_STEP,
    DONE,
    FAIL,
    MODEL_HAIKU,
    PASS,
    PUBLISH_ARTIFACT,
    PUBLISH_BUILD,
    PUBLISH_CWD,
    PUBLISH_FILES,
    PUBLISH_KEY,
    PUBLISH_OUT,
    PUBLISH_PAGE,
    PUBLISH_RUN,
    PUBLISH_SCRIPT_CMD,
    PUSH_MASTER_FILE,
    PUSH_MASTER_STEP,
    SCRATCH_DIR,
    WORK_DIR,
    allowed,
    tool_cmd,
)
from .configuration.publish import address_of, listed_targets
from .phases_test import serve_stop_step
from .steps_phase import ops_script_step, step


def push_master(c):
    a, flags, stage = c.a, c.flags, c.stage
    if (
        flags["push"] and flags["merge"] and (pr_mode.direct_flow(a) or not pr_mode.derived(a)) and pr_mode.has_origin(a)
    ):  # with the PR flow the squash lands on origin through GitHub (a protected branch is never pushed directly); a repo without `origin` has nothing to push
        rel = c.cfg["branch_release"]
        yield [
            step(
                PUSH_MASTER_STEP,
                "ops",
                MODEL_HAIKU,
                f"Stage {stage}: after the release into `{rel}`, push the release branch in each repo that was merged: `git -C <repo> -c credential.helper='!gh auth git-credential' push origin {rel}` (a nested repo: its own release branch, the one the stage branch was squashed into). "
                f"Write .work/{stage}/{PUSH_MASTER_FILE}: first line `VERDICT: DONE|FAIL`, then one line per repo (pushed / local-only / error). A repo with no `origin` remote (`git remote` empty) is local-only: report it as such, never FAIL."
                + tail(a, "{rid}", allowed(DONE, FAIL), "the failing repo and error"),
                {DONE},
                None,
                "after the release merge: push the release branch",
            )
        ]


_REPUBLISH_HEAD = "Stage {stage}: publish these artifacts again (read the live artifact first). "
_REPUBLISH_RECIPE = (
    "URL {url} has a build recipe: run `{build}` in `{cwd}` (its scratch dir is `{out_dir}`). "
    "Then read the live artifact to learn its layout. "
    "Then publish `{page}`{files} to that URL in place: never create a new artifact, omit the icon, keep the capabilities. "
)
_REPUBLISH_FILES = " plus these files ({pairs}; paths relative to `{cwd}`)"


def _republish_brief(a, stage, entries):
    """-> the republish brief: the base text, then the build recipe of each artifact target in ENTRIES."""
    out_dir = os.path.join(os.path.abspath(a.dir), WORK_DIR, stage, SCRATCH_DIR)
    text = _REPUBLISH_HEAD.replace("{stage}", str(stage))
    for e in entries.values():
        cwd = os.path.normpath(os.path.join(os.path.abspath(a.dir), e[PUBLISH_CWD]))
        pairs = ", ".join(f"`{pub}` from `{src.replace(PUBLISH_OUT, out_dir)}`" for pub, src in e[PUBLISH_FILES].items())
        text += _REPUBLISH_RECIPE.format(
            url=e[PUBLISH_ARTIFACT],
            build=e[PUBLISH_BUILD].replace(PUBLISH_OUT, shlex.quote(out_dir)),
            cwd=cwd,
            out_dir=out_dir,
            page=e[PUBLISH_PAGE].replace(PUBLISH_OUT, out_dir),
            files=_REPUBLISH_FILES.format(pairs=pairs, cwd=cwd) if pairs else "",
        )
    return text


def _target_steps(c, targets):
    """The publish steps of TARGETS: one script step for those with a `run` command, and one publisher session for the artifacts. A word of a PUBLISH line
    that names no target goes to the script too, which fails on it: nothing the plan asked for is left out without a word."""
    a, stage = c.a, c.stage
    known = {w for name, e in targets.items() for w in (name, address_of(e))}
    runs = [name for name, e in targets.items() if PUBLISH_RUN in e] + sorted(c.pub_words - known)
    artifacts = {name: e for name, e in targets.items() if PUBLISH_ARTIFACT in e}
    if runs:
        sub = f"{PUBLISH_SCRIPT_CMD} --ids {shlex.quote(','.join(runs))}"
        yield [ops_script_step(a, "publish-run", sub, {DONE}, "after push: build and publish the targets with a `run` command")]
    if artifacts:
        yield [
            step(
                "republish",
                "publisher",
                MODEL_HAIKU,
                _republish_brief(a, stage, artifacts)
                + f"Write .work/{stage}/republish.md: first line `VERDICT: DONE|FAIL`."
                + tail(a, "{rid}", allowed(DONE, FAIL), "the artifact that failed"),
                {DONE},
                None,
                "after push: republish artifacts",
            )
        ]


def publish_steps(c):
    a, flags, stage = c.a, c.flags, c.stage
    targets = listed_targets(c.cfg[PUBLISH_KEY], c.pub_words) if c.pub else {}
    if c.pub:
        yield from _target_steps(c, targets)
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
    if flags["ui"] and flags["live"] and (addresses := [address_of(e) for e in targets.values() if address_of(e)]):
        yield [
            step(
                "live-check",
                "web-tester",
                MODEL_HAIKU,
                f"Stage {stage}: open each of {', '.join(addresses)} and run the smoke list in .work/{stage}/live-check.md (what to open, what must show). "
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
    if c.flags["clean"]:
        why = "after publish: remove finished task and plan files (a failure is only a warning)"
        yield [ops_script_step(c.a, CLEANUP_STEP, CLEANUP_STEP, {DONE, FAIL}, why)]
