"""vibe_sandbox: the bubblewrap sandbox around one Mistral Vibe session.

The view is built from what is allowed: the system folders, an empty home and an empty /tmp, then one mount per folder the session needs.
No rule hides a path by name: a folder that is not mounted does not exist inside.
- usable(): one try per process of a small sandbox with every kind of mount. False (no program, a host or container that forbids it)
  keeps the text guard.
- entered(box): a context that gives the command words to put in front of the vibe command, and afterwards copies the report and the
  listed outputs to their place.

Writable: the job worktree, the job scratch dir, the output dir of the run and the session's Vibe home. The git folder is a private stand-in
(vibe_git_box); only the new commits of the session's branch come back. The report and the listed outputs are written to a private layer over
their folder. Only these files leave it, so no other file of the work folder can change. Gate runs of the session are not taken over.
LIMIT: the pipeline later runs the project's tests on the worktree outside the sandbox.
"""

import contextlib
import functools
import glob
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import NamedTuple

from . import gitx, vibe_git_box, worktree_base
from .configuration import (
    ENV_OUTPUT_FILES,
    ENV_REPORT_FILE,
    ENV_SCRATCH_DIR,
    LOCAL_CONFIG_FILE,
    PRACTICES_DIR,
    TEST_WORKER_ENV_NAMES,
    TOOLS_DIR,
    WORK_DIR,
    WT_DIR,
    project,
    report_input_path,
)
from .configuration.gate_runs import ENV_WORKERS_HELD
from .configuration.vibe_sandbox import (
    SANDBOX_CACHE_DIRS,
    SANDBOX_CMD,
    SANDBOX_EMPTY_DIRS,
    SANDBOX_END_WAIT_S,
    SANDBOX_GIT_KEYS,
    SANDBOX_PIPELINE_PARTS,
    SANDBOX_PROBE_TIMEOUT_S,
    SANDBOX_RESOLV_CONF,
    SANDBOX_SYSTEM_DIRS,
    SANDBOX_TEST_WORKERS,
    SANDBOX_TMP_DIR,
    SANDBOX_TOOL_DIRS,
)
from .vibe_log import HOOK_LOGS
from .vibe_outputs import protected_output

RO, RW = "--ro-bind", "--bind"
DEVICE_ARGS = ("--proc", "/proc", "--dev", "/dev")  # a /proc of the sandbox itself and a minimal /dev
BASE_ARGS = (
    "--die-with-parent",
    "--new-session",
    "--unshare-pid",
    "--unshare-ipc",
)  # the end of the run ends every process in it; no signal reaches one outside
PIPELINE_COMMAND = "cs-qrun"  # any cs-* command: the link on PATH leads to the pipeline home the agents' commands run from
GIT_CONFIG_NAME = ".gitconfig"
INFO_BYTES = 4096  # bwrap tells a few short lines about its first process
FIRST_PROCESS_RE = re.compile(rb'"child-pid": (\d+)\b')
VIBE_HOME_ENV = "VIBE_HOME"  # env var vibe reads its config dir from


@dataclass(frozen=True, slots=True)
class Box:
    """What one session needs: the vibe command, the folders and files it was given, and the search PATH of its environment."""

    cmd: Sequence[str]
    worktree: str
    scratch: str
    outdir: str
    home: str
    job_home: str = ""  # the private Vibe home of the session, outside every folder another session can write
    logs: Sequence[str] = ()  # its files the hooks append to: a mount each, so that no link can take their place
    report: str = ""
    outputs: Sequence[str] = ()
    read_dirs: Sequence[str] = ()
    path: str = ""
    read_only: Sequence[str] = ()  # files the session reads and must not change, also inside a writable folder


class Mounts:
    """The mounts of one sandbox, one per place: a later one for the same place replaces the earlier one.
    A deeper place is mounted after the folder it is in."""

    def __init__(self) -> None:
        self._at: dict[str, list[str]] = {}

    def bind(self, kind, paths: Iterable[str]) -> None:
        """Show each of PATHS that exists at its own place, KIND is RO or RW; an empty text is no path."""
        for path in map(os.path.abspath, filter(None, paths)):
            if os.path.exists(path):
                self._at[path] = [kind, path, path]

    def discard(self, paths: Iterable[str]) -> None:
        """Show each folder of PATHS; what the session writes there is dropped."""
        for path in paths:
            if os.path.isdir(path):
                self._at[path] = ["--overlay-src", path, "--tmp-overlay", path]

    def layer(self, folder, upper, work) -> None:
        """Show FOLDER; what the session writes there lands in UPPER."""
        self._at[folder] = ["--overlay-src", folder, "--overlay", upper, work, folder]

    def file(self, source, place, kind=RO) -> None:
        """Show the file SOURCE at PLACE."""
        self._at[place] = [kind, source, place]

    def empty(self, place) -> None:
        self._at[place] = ["--tmpfs", place]

    def _shown(self, place) -> bool:
        """True when PLACE is read-only at its own path and so is the nearest mounted folder above it: one mount shows both.
        A second one would fail on a link."""
        folder = os.path.dirname(place)
        while folder not in self._at and folder != os.path.dirname(folder):
            folder = os.path.dirname(folder)
        return self._at[place] == [RO, place, place] and self._at.get(folder) == [RO, folder, folder]

    def argv(self) -> list[str]:
        places = sorted(self._at, key=lambda p: (p.rstrip(os.sep).count(os.sep), p))
        return [word for place in places if not self._shown(place) for word in self._at[place]]


def _system(mounts, home) -> None:
    mounts.bind(RO, SANDBOX_SYSTEM_DIRS)
    mounts.bind(RO, [os.path.realpath(SANDBOX_RESOLV_CONF)])
    mounts.empty(SANDBOX_TMP_DIR)
    mounts.empty(home)
    for name in SANDBOX_EMPTY_DIRS:
        mounts.empty(os.path.join(home, name))


def _command(mounts, home) -> list[str]:
    """-> the bwrap call up to its options. The empty folders that hold the mounts turn read-only last,
    so a write beside a mount fails instead of being lost."""
    return [SANDBOX_CMD, *BASE_ARGS, *mounts.argv(), *DEVICE_ARGS, "--remount-ro", home, "--remount-ro", "/"]


def _home_paths(home, patterns, name="") -> list[str]:
    """-> the existing paths under HOME that PATTERNS name; {project} is NAME (a pattern with it gives none without a name)."""
    named = [p.replace("{project}", glob.escape(name)) for p in patterns if name or "{project}" not in p]
    return [path for p in named for path in glob.glob(os.path.join(glob.escape(home), p))]


def _toolchain(mounts, box, roots) -> None:
    """The programs: the vibe command, each folder of PATH, the language toolchains and caches, the pipeline home behind the cs-* commands, and the
    Python that runs the pipeline: the hooks of the session start with it, and a hook that cannot start blocks every call."""
    mounts.bind(RO, [d for d in box.path.split(os.pathsep) if os.path.isabs(d) and not vibe_git_box.inside(box.home, os.path.abspath(d))])
    mounts.bind(RO, _home_paths(box.home, SANDBOX_TOOL_DIRS))
    mounts.bind(RO, [p for w in box.cmd if os.path.isabs(w) for p in (w, os.path.realpath(w))])
    mounts.discard(path for root in roots for path in _home_paths(box.home, SANDBOX_CACHE_DIRS, os.path.basename(root)))
    command = shutil.which(PIPELINE_COMMAND, path=box.path)
    if command:
        base = os.path.dirname(os.path.dirname(os.path.realpath(command)))
        mounts.bind(RO, [os.path.join(base, part) for part in SANDBOX_PIPELINE_PARTS])
    mounts.bind(RO, (PRACTICES_DIR, TOOLS_DIR, sys.prefix))


def _project_files(mounts, box, roots) -> None:
    """The files of the project around the worktree: its settings, the record of its job worktrees, the linked packages and the files its test_env names."""
    worktree = os.path.abspath(box.worktree)
    mounts.bind(RO, [os.path.join(os.path.dirname(worktree), ".branch")])
    for root in roots:
        mounts.bind(RO, [os.path.join(root, name) for name in ("pipeline.json", LOCAL_CONFIG_FILE)])
        mounts.bind(RO, glob.glob(os.path.join(glob.escape(root), WT_DIR, "*", "manifest.json")))
        env = project(root).get("test_env") or {}
        named = [os.path.abspath(v) for v in map(str, env.values()) if os.path.isabs(v)]
        mounts.bind(RO, [p for p in named if p != root and not vibe_git_box.inside(box.home, p)])
    folder = os.path.dirname(worktree)
    while folder != os.path.dirname(folder) and folder != box.home:
        mounts.bind(RO, [p for name in worktree_base.LINK if not os.path.islink(p := os.path.join(folder, name))])  # a link could lead anywhere
        folder = os.path.dirname(folder)


def _git(mounts, box, private, found) -> list[vibe_git_box.Private]:
    """Show a private git folder in the place of the real one of each checkout FOUND, with the real objects and hooks read-only.
    A `.git` entry of the worktree that belongs to no checkout cannot be changed."""
    boxes = vibe_git_box.privates(private, found)
    for git in boxes:
        mounts.file(git.folder, git.common, RW)
        for real, place in git.shown:
            mounts.file(real, place)
        mounts.bind(RO, [os.path.join(git.common, "hooks"), *(os.path.join(d, "modules") for c in git.checkouts for d in (c.common, c.own))])
        for checkout in git.checkouts:
            if checkout.linked:
                mounts.file(git.git_file(checkout), os.path.join(checkout.path, vibe_git_box.DOT_GIT))
    return boxes


def _git_settings(mounts, box, private) -> None:
    """A git settings file with only the user's SANDBOX_GIT_KEYS, in place of the user's own one."""
    path = os.path.join(private, "gitconfig")
    for key in SANDBOX_GIT_KEYS:
        value = gitx.try_text(box.home, "config", "--global", "--includes", "--get", key).strip()
        if value:
            gitx.out(box.home, "config", "--file", path, key, value)
            if key == "core.hooksPath":
                mounts.bind(RO, [os.path.expanduser(value)])
    if os.path.exists(path):
        mounts.file(path, os.path.join(box.home, GIT_CONFIG_NAME))


def _own_files(box) -> list[str]:
    """-> the files outside the worktree and the scratch dir the session may write: its report, the input file of the report and the listed outputs."""
    report = [box.report, report_input_path(box.report)] if box.report else []
    files = [os.path.abspath(p) for p in (*report, *(o for o in box.outputs if not protected_output(o)))]
    return [p for p in files if not vibe_git_box.inside(p, os.path.abspath(box.worktree)) and not vibe_git_box.inside(p, os.path.abspath(box.scratch))]


def _layers(mounts, files, private) -> list[tuple[str, str]]:
    """One private layer over the folder of each of FILES -> (file, its place in the layer)."""
    uppers: dict[str, str] = {}
    for folder in sorted({os.path.dirname(p) for p in files}):
        os.makedirs(folder, exist_ok=True)
        upper, work = (os.path.join(private, f"{kind}{len(uppers)}") for kind in ("upper", "work"))
        os.mkdir(upper)
        os.mkdir(work)
        mounts.layer(folder, upper, work)
        uppers[folder] = upper
    return [(p, os.path.join(uppers[os.path.dirname(p)], os.path.basename(p))) for p in files]


def _keep(written) -> None:
    """Copy each file the session wrote from its layer to its place. A link is not followed: it could name any file of the host."""
    for place, source in written:
        if os.path.isfile(source) and not os.path.islink(source):
            shutil.copyfile(source, place)


def _roots(box) -> list[str]:
    """-> the project folders of the session: the parent of each work folder it reads and the folder of the main checkout."""
    found = [os.path.dirname(os.path.abspath(d)) for d in box.read_dirs if os.path.basename(os.path.normpath(d)) == WORK_DIR]
    common = vibe_git_box.common_of(os.path.abspath(box.worktree))
    return list(dict.fromkeys([*found, *([os.path.dirname(common)] if common else [])]))


def _session_dirs(mounts, box) -> None:
    """The folders the session was given. The settings and hooks of its Vibe home are read-only, so it cannot switch its own rules off."""
    worktree = os.path.abspath(box.worktree)
    mounts.bind(RO, [d for d in box.read_dirs if not vibe_git_box.inside(os.path.abspath(d), worktree)])
    mounts.bind(RW, [box.worktree, box.scratch, box.outdir, box.job_home, *box.logs])
    mounts.bind(RO, box.read_only)
    mounts.bind(RO, [os.path.join(worktree, WT_DIR)])  # a session of the main checkout: the job worktrees of others


def _workers() -> list[str]:
    """-> the bwrap options that give a test run inside a fixed count of workers. It takes none from the shared pool: a session that can write the
    pool's lock files can stop every other test run."""
    names = {ENV_WORKERS_HELD: "1", **dict.fromkeys(TEST_WORKER_ENV_NAMES, str(SANDBOX_TEST_WORKERS))}
    return [word for name, value in names.items() for word in ("--setenv", name, value)]


def _wait_for_end(info) -> None:
    """Return when no process of the sandbox runs any more. INFO: the read end of the pipe bwrap named its first process on. A killed bwrap takes
    the others with it, but a moment later, and a file one of them writes then would escape the checks. The end of the first process is the end of all."""
    named = FIRST_PROCESS_RE.search(os.read(info.fileno(), INFO_BYTES))  # nothing: bwrap did not get that far
    if not named:
        return
    try:
        first = os.pidfd_open(int(named[1]))
    except ProcessLookupError:
        return
    try:
        # a number given to another process since then is no first process of a sandbox
        if _is_first_process(int(named[1])) and not select.select([first], [], [], SANDBOX_END_WAIT_S)[0]:
            raise vibe_git_box.SandboxError("a process of the session did not end")
    finally:
        os.close(first)


def _is_first_process(pid) -> bool:
    """True when PID is the first process of a pid namespace below this one."""
    try:
        with open(f"/proc/{pid}/status", encoding="utf-8", errors="replace") as f:
            ids = next((line.split()[1:] for line in f if line.startswith("NSpid:")), [])
    except OSError:
        return False
    return len(ids) > 1 and ids[-1] == "1"


class Start(NamedTuple):
    """How to start a command: the WORDS in front of it and the file descriptors FDS it inherits."""

    words: list[str]
    fds: tuple[int, ...] = ()


def private_parent(writable) -> str:
    """-> the folder for the private files of a run: the temp dir, unless it is in one of the folders WRITABLE, which sessions can write."""
    parent = os.path.realpath(tempfile.gettempdir())
    return SANDBOX_TMP_DIR if any(vibe_git_box.inside(parent, os.path.realpath(p)) for p in writable) else parent


@contextlib.contextmanager
def entered(box) -> Generator[Start]:
    """The start of the vibe command of BOX inside its sandbox. When it is over, in this order: every process in it has ended, the `.git` entries the
    session made are gone, its new commits are on their branches, and its report and listed outputs are in their place.
    Raises SandboxError when the session left a branch the pipeline does not take over."""
    worktree = os.path.abspath(box.worktree)
    read_end, write_end = os.pipe()
    with (
        open(read_end, "rb", buffering=0) as info,
        open(write_end, "wb", buffering=0) as told,
        tempfile.TemporaryDirectory(prefix="vibe-box-", dir=private_parent((box.worktree, box.scratch))) as private,
    ):
        mounts, roots = Mounts(), _roots(box)
        found = vibe_git_box.checkouts(worktree, roots)
        strays = vibe_git_box.Strays(worktree, found)
        _system(mounts, box.home)
        _toolchain(mounts, box, roots)
        _project_files(mounts, box, roots)
        _session_dirs(mounts, box)
        mounts.bind(RO, [p for p in strays.before if not os.path.islink(p)])
        written = _layers(mounts, _own_files(box), private)
        boxes = _git(mounts, box, private, found)
        _git_settings(mounts, box, private)
        vibe_git_box.mark(found)
        try:
            yield Start([*_command(mounts, box.home), *_workers(), "--info-fd", str(told.fileno()), "--chdir", worktree, "--"], (told.fileno(),))
        finally:
            told.close()
            _wait_for_end(info)
            strays.clear()
            _keep(written)
            for git in boxes:
                git.take_over()


@contextlib.contextmanager
def unboxed(_outdir) -> Generator[Start]:
    """The start of a run with no sandbox."""
    yield Start([])


def output_files(env) -> list[str]:
    """-> the listed output files the driver names in ENV."""
    return [p for p in (env or {}).get(ENV_OUTPUT_FILES, "").split(os.pathsep) if p]


def starter(sandbox, cmd, worktree, env, home, reads) -> Callable[[str], AbstractContextManager[Start]]:
    """-> the context factory of one run, called with the output dir of each attempt: SANDBOX (entered) with the Box of the run, or unboxed when it is None.
    ENV: the environment of the session with the scratch dir, its Vibe home and the report. READS: (the folders, the files) the session only reads."""
    if sandbox is None:
        return unboxed
    program = shutil.which(cmd[0], path=env.get("PATH")) or cmd[0]
    return lambda outdir: sandbox(
        Box(
            cmd=(program, *cmd[1:]),
            worktree=worktree,
            scratch=env[ENV_SCRATCH_DIR],
            outdir=outdir,
            home=home,
            report=env.get(ENV_REPORT_FILE, ""),
            outputs=output_files(env),
            read_dirs=reads[0],
            read_only=reads[1],
            job_home=env[VIBE_HOME_ENV],
            logs=[os.path.join(env[VIBE_HOME_ENV], name) for name in HOOK_LOGS],
            path=env.get("PATH", ""),
        )
    )


def probe(run=subprocess.run) -> bool:
    """True when this host starts a sandbox with every kind of mount a session uses."""
    home = os.path.expanduser("~")
    with tempfile.TemporaryDirectory(prefix="vibe-probe-") as folder:
        mounts = Mounts()
        _system(mounts, home)
        for name in ("shown", "upper", "work", "bound"):
            os.mkdir(os.path.join(folder, name))
        shown, upper, work, bound = (os.path.join(folder, name) for name in ("shown", "upper", "work", "bound"))
        mounts.layer(shown, upper, work)
        mounts.bind(RW, [bound])
        argv = [*_command(mounts, home), "--", "touch", os.path.join(shown, "a"), os.path.join(bound, "b")]
        try:
            done = run(argv, capture_output=True, timeout=SANDBOX_PROBE_TIMEOUT_S, check=False).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
        return done and os.path.exists(os.path.join(upper, "a")) and os.path.exists(os.path.join(bound, "b"))


@functools.cache
def usable() -> bool:
    """probe(), asked once per process: the host does not change under a run."""
    return probe()
