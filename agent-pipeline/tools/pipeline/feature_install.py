"""pipeline_install_check for the feature driver: after a phase merge the installed pipeline must match the repo,
and a sync runs when the setting asks for it."""

import subprocess

from . import driver_probe, gitx, install_gate
from . import plan_files as pf
from .configuration import TEST_TIMEOUT_EXIT, limit_text, project, repo_dir, tool_setting, work_branch
from .run import Run

WORK_BRANCH_PLACEHOLDER = "{work_branch}"  # in pipeline_install_check: replaced by the project's work branch name


def _run_install_cmd(cmd: str, branch: str, cfg: dict, repo: str, run, wait_s: float = 0) -> subprocess.CompletedProcess:
    """Run one pipeline_install_* command in REPO with the work branch name in place of the placeholder; a run past its time limit is a failed one.
    WAIT_S is added to the limit."""
    limit = tool_setting("LONG_CMD_TIMEOUT_S", cfg=cfg)  # the workspace's: REPO may hold its own pipeline.json
    limit += wait_s
    # the command is set by the project's pipeline.json, not by user input
    try:
        return run(  # noqa: S604  # nosec B602,B604  # KEEP: the command comes from the project's pipeline.json, not user input
            cmd.replace(WORK_BRANCH_PLACEHOLDER, branch),
            shell=True,
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=limit,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(cmd, TEST_TIMEOUT_EXIT, stdout="", stderr=f"{e}: {limit_text('LONG_CMD_TIMEOUT_S', limit)}")


def _install_branch(cfg, repo: str, own: str) -> str:
    """The work branch name for the placeholder; the release branch once the work branch is gone (the last phase merged and removed it)."""
    branch = work_branch(cfg, own)
    if gitx.run(repo, "rev-parse", "--verify", "-q", f"refs/heads/{branch}").returncode == 0:
        return branch
    return cfg["branch_release"]


def _install_block(repo: str, branch: str, r: subprocess.CompletedProcess) -> str:
    tail = (r.stdout + r.stderr).splitlines()[-5:]
    sync = "scripts/sync-claude-config.sh --apply"
    # --apply refuses a checkout that is not on master: name the stage branch when it is the checked-out one.
    if gitx.try_text(repo, "branch", "--show-current").strip() == branch:
        sync += f" --ref {branch}"
    return f"installed pipeline older than repo: sync ({sync}), then relaunch\n" + "\n".join(tail)


def install_check(a, run=subprocess.run) -> str | None:
    """-> None when the installed pipeline matches the repo or the check is off (`pipeline_install_check`), else the block text. Exit 0 = match; any other exit
    = older or unknown. A failed check runs `pipeline_install_sync` (when set) and checks again; a failed sync or a check still failing blocks."""
    cfg = project(a.dir)
    cmd = cfg.get("pipeline_install_check")
    if not cmd:
        return None
    own = getattr(a, "feature", None) or a.stage
    if rival := driver_probe.other_driver(a.dir, own):  # a driver of another stage switches branches in the main checkout: the sync would race it
        print(f"install check skipped: driver of {rival} running")
        return None
    repo = repo_dir(a.dir, cfg)
    sync = cfg.get("pipeline_install_sync")
    branch = _install_branch(cfg, repo, own) if sync else work_branch(cfg, own)
    r = _run_install_cmd(cmd, branch, cfg, repo, run)
    if r.returncode == 0:
        return None
    if sync:
        # no step of this driver runs now: it opens its gate for its own sync, which first waits for the running steps of the other projects' drivers
        with install_gate.opened():
            s = _run_install_cmd(sync, branch, cfg, repo, run, wait_s=tool_setting("SESSION_TIMEOUT_S", cfg=cfg))
        if s.returncode != 0:
            return _install_block(repo, branch, s)
        r = _run_install_cmd(cmd, branch, cfg, repo, run)
        if r.returncode == 0:
            return None
    return _install_block(repo, branch, r)


def install_check_due(a) -> bool:
    """-> True after a phase merge while a phase is open; after the last one too when `pipeline_install_sync` is set, so the installed copy gets the merged
    code."""
    if pf.next_open_phase(pf.read_phases(Run(dir=a.dir, feature=a.feature))) is not None:
        return True
    return bool(project(a.dir).get("pipeline_install_sync"))
