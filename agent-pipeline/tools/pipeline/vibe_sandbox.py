"""vibe_sandbox: the bubblewrap sandbox around one Mistral Vibe session.

The view is built from what is allowed: the system folders, an empty home and an empty /tmp, then one mount per folder the session needs.
No rule hides a path by name: a folder that is not mounted does not exist inside.
- usable(): one try per process of a small sandbox with every kind of mount. False (no program, a host or container that forbids it)
  keeps the text guard.
- entered(box): a context that gives the command words to put in front of the vibe command, and afterwards copies the report and the
  listed outputs to their place and appends the gate runs of the session to the project's log.

Writable: the job worktree, the job scratch dir, the output dir of the run, the shared test-worker files, and of the git folder only what
a commit writes (objects, the folder of the job branch and its log, the git folder of the worktree). The report and the listed outputs
are written to a private layer over their folder. Only these files leave it, so no other file of the work folder can change.
LIMIT: the pipeline later runs the project's tests on the worktree outside the sandbox.
"""

import contextlib
import functools
import glob
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass

from . import gate_record, gitx, worker_pool, worktree_base
from .configuration import (
    ENV_OUTPUT_FILES,
    ENV_REPORT_FILE,
    ENV_SCRATCH_DIR,
    LOCAL_CONFIG_FILE,
    PRACTICES_DIR,
    TOOLS_DIR,
    WORK_DIR,
    WT_DIR,
    project,
    report_input_path,
)
from .configuration.vibe_sandbox import (
    SANDBOX_CACHE_DIRS,
    SANDBOX_CMD,
    SANDBOX_EMPTY_DIRS,
    SANDBOX_GIT_KEYS,
    SANDBOX_GIT_READ_ONLY,
    SANDBOX_GITDIR_READ_ONLY,
    SANDBOX_PIPELINE_PARTS,
    SANDBOX_PROBE_TIMEOUT_S,
    SANDBOX_RESOLV_CONF,
    SANDBOX_SYSTEM_DIRS,
    SANDBOX_TMP_DIR,
    SANDBOX_TOOL_DIRS,
)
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


@dataclass(frozen=True, slots=True)
class Box:
    """What one session needs: the vibe command, the folders and files it was given, and the search PATH of its environment."""

    cmd: Sequence[str]
    worktree: str
    scratch: str
    outdir: str
    home: str
    report: str = ""
    outputs: Sequence[str] = ()
    read_dirs: Sequence[str] = ()
    path: str = ""
    read_only: Sequence[str] = ()  # files the session reads and must not change, also inside a writable folder


def _inside(path, folder) -> bool:
    """True when PATH is FOLDER or below it, as spelled."""
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


class Mounts:
    """The mounts of one sandbox, one per place: a later one for the same place replaces the earlier one.
    A deeper place is mounted after the folder it is in."""

    def __init__(self) -> None:
        self._at: dict[str, list[str]] = {}

    def bind(self, kind, paths: Iterable[str]) -> None:
        """Show each of PATHS that exists at its own place, KIND is RO or RW."""
        for path in map(os.path.abspath, paths):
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
    """The programs: the vibe command, each folder of PATH, the language toolchains and caches, and the pipeline home behind the cs-* commands."""
    mounts.bind(RO, [d for d in box.path.split(os.pathsep) if os.path.isabs(d) and not _inside(box.home, os.path.abspath(d))])
    mounts.bind(RO, _home_paths(box.home, SANDBOX_TOOL_DIRS))
    mounts.bind(RO, [p for w in box.cmd if os.path.isabs(w) for p in (w, os.path.realpath(w))])
    mounts.discard(path for root in roots for path in _home_paths(box.home, SANDBOX_CACHE_DIRS, os.path.basename(root)))
    command = shutil.which(PIPELINE_COMMAND, path=box.path)
    if command:
        base = os.path.dirname(os.path.dirname(os.path.realpath(command)))
        mounts.bind(RO, [os.path.join(base, part) for part in SANDBOX_PIPELINE_PARTS])
    mounts.bind(RO, (PRACTICES_DIR, TOOLS_DIR))


def _project_files(mounts, box, roots) -> None:
    """The files of the project around the worktree: its settings, the record of its job worktrees, the linked packages and the files its test_env names."""
    worktree = os.path.abspath(box.worktree)
    for root in roots:
        mounts.bind(RO, [os.path.join(root, name) for name in ("pipeline.json", LOCAL_CONFIG_FILE)])
        mounts.bind(RO, glob.glob(os.path.join(glob.escape(root), WT_DIR, "*", "manifest.json")))
        env = project(root).get("test_env") or {}
        mounts.bind(RO, [v for v in map(str, env.values()) if os.path.isabs(v) and not _inside(box.home, os.path.abspath(v)) and os.path.abspath(v) != root])
    folder = os.path.dirname(worktree)
    while folder != os.path.dirname(folder) and folder != box.home:
        mounts.bind(RO, [p for name in worktree_base.LINK if not os.path.islink(p := os.path.join(folder, name))])  # a link could lead anywhere
        folder = os.path.dirname(folder)


def _branch_folders(checkout, common) -> list[str]:
    """-> the folders of COMMON that hold the branch of CHECKOUT and its log; made when missing (a packed branch has none). None for a detached HEAD."""
    ref = gitx.try_text(checkout, "symbolic-ref", "-q", "HEAD").strip()
    if not ref:
        return []
    folders = [os.path.join(common, os.path.dirname(ref)), os.path.join(common, "logs", os.path.dirname(ref))]
    for folder in folders:
        os.makedirs(folder, exist_ok=True)
    return folders


def _git_folders(checkout) -> list[str]:
    """-> [git folder, common git folder] of CHECKOUT, [] when it is no git checkout."""
    text = gitx.try_text(checkout, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    return text.splitlines()


def _records(mounts, common, private) -> tuple[str, str, int]:
    """Give the session a copy of the gate-run log of the git folder COMMON to append to -> (the log, the copy, the size it starts with)."""
    log = os.path.join(common, gate_record.RECORD_FILE)
    handle, copy = tempfile.mkstemp(dir=private)
    os.close(handle)
    with open(log, "ab"):  # the read-only folder needs a file to mount the copy on
        pass
    shutil.copyfile(log, copy)
    mounts.file(copy, log, RW)
    return log, copy, os.path.getsize(copy)


def _keep_records(logs) -> None:
    """Append to each gate-run log the lines the session added to its copy. What the log held before cannot change, and a line that is no record is dropped."""
    for log, copy, size in logs:
        with open(copy, "rb") as f:
            f.seek(size)
            added = [line for line in f.read().splitlines() if gate_record.is_record(line)]
        if added:
            with open(log, "ab") as f:
                f.write(b"".join(line + b"\n" for line in added))


def _git(mounts, box, private) -> list[tuple[str, str, int]]:
    """The git folders of the worktree and of each nested checkout that belongs to the same project: readable, and writable only where a commit writes.
    -> the gate-run logs whose new lines _keep_records takes over."""
    worktree = os.path.abspath(box.worktree)
    main = _git_folders(worktree)
    if not main:
        return []
    logs = {}
    owner = os.path.dirname(main[1])
    for rel in ("", *worktree_base.checkouts_in(worktree)):
        checkout = os.path.join(worktree, rel) if rel else worktree
        folders = _git_folders(checkout)
        if not folders or not _inside(folders[1], owner):  # a nested `.git` file is the session's own text: it opens no other project
            continue
        own, common = folders
        if rel:
            mounts.bind(RW, [checkout])  # a mount of its own cannot be moved away
        if own == common:
            os.makedirs(os.path.join(common, "hooks"), exist_ok=True)
        else:
            mounts.bind(RO, [common, os.path.join(checkout, ".git")])
            mounts.bind(RW, [own, os.path.join(common, "objects"), *_branch_folders(checkout, common)])
            mounts.bind(RO, [os.path.join(own, name) for name in SANDBOX_GITDIR_READ_ONLY])
            logs[common] = _records(mounts, common, private)
        mounts.bind(RO, [os.path.join(common, name) for name in SANDBOX_GIT_READ_ONLY])
    return list(logs.values())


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
    return [p for p in files if not _inside(p, os.path.abspath(box.worktree)) and not _inside(p, os.path.abspath(box.scratch))]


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
    found += [os.path.dirname(common) for common in _git_folders(box.worktree)[1:]]
    return list(dict.fromkeys(found))


def _session_dirs(mounts, box) -> None:
    """The folders the session was given. The settings and hooks of its Vibe home are read-only, so it cannot switch its own rules off."""
    worktree = os.path.abspath(box.worktree)
    mounts.bind(RO, [d for d in box.read_dirs if not _inside(os.path.abspath(d), worktree)])
    mounts.bind(RW, [box.worktree, box.scratch, box.outdir, worker_pool.shared_dir()])
    mounts.bind(RO, box.read_only)
    mounts.bind(RO, [os.path.join(worktree, WT_DIR)])  # a session of the main checkout: the job worktrees of others


@contextlib.contextmanager
def entered(box) -> Generator[list[str]]:
    """The command words that start the vibe command of BOX inside its sandbox.
    At the end the files the session may write outside its worktree are copied to their place."""
    worktree = os.path.abspath(box.worktree)
    with tempfile.TemporaryDirectory(prefix="vibe-box-") as private:
        mounts, roots = Mounts(), _roots(box)
        _system(mounts, box.home)
        _toolchain(mounts, box, roots)
        _project_files(mounts, box, roots)
        _session_dirs(mounts, box)
        written = _layers(mounts, _own_files(box), private)
        logs = _git(mounts, box, private)
        _git_settings(mounts, box, private)
        try:
            yield [*_command(mounts, box.home), "--chdir", worktree, "--"]
        finally:
            _keep(written)
            _keep_records(logs)


@contextlib.contextmanager
def unboxed(_outdir) -> Generator[list[str]]:
    """The start of a run with no sandbox: no word in front of the command."""
    yield []


def output_files(env) -> list[str]:
    """-> the listed output files the driver names in ENV."""
    return [p for p in (env or {}).get(ENV_OUTPUT_FILES, "").split(os.pathsep) if p]


def starter(sandbox, cmd, worktree, env, home, reads) -> Callable[[str], AbstractContextManager[list[str]]]:
    """-> the context factory of one run, called with the output dir of each attempt: SANDBOX (entered) with the Box of the run, or unboxed when it is None.
    ENV: the environment of the session with the scratch dir and the report. READS: (the folders, the files) the session only reads."""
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
