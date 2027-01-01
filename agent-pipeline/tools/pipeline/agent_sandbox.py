"""agent_sandbox: the bubblewrap sandbox around one agent session, whatever agent program runs in it.
What is special to a program (its home, its logs, its API hosts) comes in from its provider module.

The view is built from what is allowed: the system folders, an empty home and an empty /tmp, then one mount per folder the session needs.
No rule hides a path by name: a folder that is not mounted does not exist inside.
- trial(): a command that shows whether the host starts such a sandbox (sandbox_host asks).
- entered(box): a context that gives the command words to put in front of the command of the session, and afterwards copies the report and the
  listed outputs to their place.

Writable: the worktree, the output dir of the run and the private home of the agent program.
The scratch dir is readable, and what the session writes there is dropped.
The main checkout is read-only, but for a session whose brief has it commit there (sandbox_main). The git folder is a private stand-in
(sandbox_git); only the new commits of the session's branch come back. The report and the listed outputs are written to a private layer over
their folder. Only these files leave it, so no other file of the work folder can change. Gate runs of the session are not taken over.
LIMIT: the pipeline later runs the project's tests on the worktree outside the sandbox.
"""

import asyncio
import contextlib
import glob
import os
import re
import select
import shutil
import stat
import sys
import tempfile
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import NamedTuple

from . import gitx, net_filter, sandbox_git, sandbox_main, worktree_base
from .configuration import (
    ENV_AGENT_KIND,
    ENV_OUTPUT_FILES,
    ENV_PLAN_FOLDER,
    ENV_REPORT_FILE,
    ENV_REPORT_FILES,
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
from .configuration.net_filter import NET_PROXY_ENV
from .configuration.outputs import protected_output
from .configuration.sandbox import (
    SANDBOX_CACHE_DIRS,
    SANDBOX_CMD,
    SANDBOX_EMPTY_DIRS,
    SANDBOX_END_WAIT_S,
    SANDBOX_GIT_KEYS,
    SANDBOX_MAIN_READ_ONLY,
    SANDBOX_PIPELINE_PARTS,
    SANDBOX_PLAN_FILE_RE,
    SANDBOX_PLAN_FILES,
    SANDBOX_SYSTEM_DIRS,
    SANDBOX_TEST_WORKERS,
    SANDBOX_TMP_DIR,
    SANDBOX_TOOL_DIRS,
)

RO, RW = "--ro-bind", "--bind"
DEVICE_ARGS = ("--proc", "/proc", "--dev", "/dev")  # a /proc of the sandbox itself and a minimal /dev
BASE_ARGS = (
    "--die-with-parent",
    "--new-session",
    "--unshare-pid",
    "--unshare-ipc",
)  # the end of the run ends every process in it; no signal reaches one outside
NETWORK_ARGS = ("--unshare-net",)  # the network is a loopback device of its own
PIPELINE_COMMAND = "cs-qrun"  # any cs-* command: the link on PATH leads to the pipeline home the agents' commands run from
GIT_CONFIG_NAME = ".gitconfig"
INFO_BYTES = 4096  # bwrap tells a few short lines about its first process
FIRST_PROCESS_RE = re.compile(rb'"child-pid": (\d+)\b')


@dataclass(frozen=True, slots=True)
class Box:
    """What one session needs: its command, the folders and files it was given, and the search PATH of its environment."""

    cmd: Sequence[str]
    worktree: str
    scratch: str
    outdir: str
    home: str
    job_home: str = ""  # the private home of the agent program, outside every folder another session can write
    logs: Sequence[str] = ()  # its files the hooks append to: a mount each, so that no link can take their place
    agent: str = ""
    reports: Sequence[str] = ()
    plan_folder: str = ""  # the folder of the plan an architect session writes
    outputs: Sequence[str] = ()
    read_dirs: Sequence[str] = ()
    path: str = ""
    read_only: Sequence[str] = ()  # files the session reads and must not change, also inside a writable folder
    hosts: Sequence[str] = ()  # the hosts the session reaches, through the network filter; none: no network
    proxy_env: Sequence[tuple[str, str]] = NET_PROXY_ENV  # the variables that point its program at the filter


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

    def cover(self, files: Iterable[str]) -> None:
        """Show an empty device in the place of each of the host's FILES that a mount would show."""
        found = []
        for place, words in self._at.items():
            if words[0] == "--tmpfs":  # shows nothing of the host
                continue
            source = os.path.realpath(words[1])
            for path in filter(lambda p: sandbox_git.inside(p, source), map(os.path.realpath, files)):
                seen = os.path.normpath(os.path.join(place, os.path.relpath(path, source)))
                found += [seen] if self._mount_of(seen) == place else []
        for seen in found:
            self._at[seen] = [RO, os.devnull, seen]

    def _mount_of(self, path) -> str:
        """-> the place of the deepest mount PATH is in; "/" when none is."""
        while path not in self._at and path != os.path.dirname(path):
            path = os.path.dirname(path)
        return path

    def _shown(self, place) -> bool:
        """True when PLACE is read-only at its own path and so is the nearest mounted folder above it: one mount shows both.
        A second one would fail on a link."""
        folder = self._mount_of(os.path.dirname(place))
        return self._at[place] == [RO, place, place] and self._at.get(folder) == [RO, folder, folder]

    def argv(self) -> list[str]:
        places = sorted(self._at, key=lambda p: (p.rstrip(os.sep).count(os.sep), p))
        return [word for place in places if not self._shown(place) for word in self._at[place]]


def _system(mounts, home) -> None:
    mounts.bind(RO, SANDBOX_SYSTEM_DIRS)
    mounts.empty(SANDBOX_TMP_DIR)
    mounts.empty(home)
    for name in SANDBOX_EMPTY_DIRS:
        mounts.empty(os.path.join(home, name))


def _command(mounts, home, isolation=(*BASE_ARGS, *NETWORK_ARGS)) -> list[str]:
    """-> the bwrap call up to its options, with the namespaces of ISOLATION. The empty folders that hold the mounts turn read-only last,
    so a write beside a mount fails instead of being lost."""
    return [SANDBOX_CMD, *isolation, *mounts.argv(), *DEVICE_ARGS, "--remount-ro", home, "--remount-ro", "/"]


def _home_paths(home, patterns, name="") -> list[str]:
    """-> the existing paths under HOME that PATTERNS name; {project} is NAME (a pattern with it gives none without a name)."""
    named = [p.replace("{project}", glob.escape(name)) for p in patterns if name or "{project}" not in p]
    return [path for p in named for path in glob.glob(os.path.join(glob.escape(home), p))]


def _toolchain(mounts, box, roots) -> None:
    """The programs: the command of the session, each folder of PATH, the language toolchains and caches, the pipeline home behind the cs-* commands, and the
    Python that runs the pipeline: the hooks of the session start with it, and a hook that cannot start blocks every call."""
    mounts.bind(RO, [d for d in box.path.split(os.pathsep) if os.path.isabs(d) and not sandbox_git.inside(box.home, os.path.abspath(d))])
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
        mounts.bind(RO, [p for p in named if p != root and not sandbox_git.inside(box.home, p)])
    folder = os.path.dirname(worktree)
    while folder != os.path.dirname(folder) and folder != box.home:
        mounts.bind(RO, [p for name in worktree_base.LINK if not os.path.islink(p := os.path.join(folder, name))])  # a link could lead anywhere
        folder = os.path.dirname(folder)


def _git(mounts, box, private, found) -> list[sandbox_git.Private]:
    """Show a private git folder in the place of the real one of each checkout FOUND, with the real objects and hooks read-only.
    A `.git` entry of the worktree that belongs to no checkout cannot be changed."""
    boxes = sandbox_git.privates(private, found)
    for git in boxes:
        mounts.file(git.folder, git.common, RW)
        for real, place in git.shown:
            mounts.file(real, place)
        mounts.bind(RO, [os.path.join(git.common, "hooks"), *(os.path.join(d, "modules") for c in git.checkouts for d in (c.common, c.own))])
        for checkout in git.checkouts:
            if checkout.linked:
                mounts.file(git.git_file(checkout), os.path.join(checkout.path, sandbox_git.DOT_GIT))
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


def _own_files(box, read_only) -> list[str]:
    """-> the files in the READ_ONLY folders, or outside the worktree and the scratch dir, that the session may write: its reports, the input file of each
    and the listed outputs."""
    reports = [name for report in box.reports for name in (report, report_input_path(report))]
    files = [os.path.abspath(p) for p in (*reports, *(o for o in box.outputs if not protected_output(o)))]
    worktree, scratch = os.path.abspath(box.worktree), os.path.abspath(box.scratch)
    inside = sandbox_git.inside
    return [p for p in files if not inside(p, scratch) and (not inside(p, worktree) or any(inside(p, c) for c in read_only))]


def _layers(mounts, folders, private) -> dict[str, str]:
    """One private layer over each of FOLDERS -> {folder: the folder that gets what the session writes there}."""
    uppers: dict[str, str] = {}
    for folder in sorted(folders):
        os.makedirs(folder, exist_ok=True)
        upper, work = (os.path.join(private, f"{kind}{len(uppers)}") for kind in ("upper", "work"))
        os.mkdir(upper)
        os.mkdir(work)
        mounts.layer(folder, upper, work)
        uppers[folder] = upper
    return uppers


def _keep(files, uppers) -> None:
    """Copy each of FILES the session wrote from its layer to its place. A link is not followed: it could name any file of the host."""
    for place in files:
        source = os.path.join(uppers[os.path.dirname(place)], os.path.basename(place))
        if os.path.isfile(source) and not os.path.islink(source):
            shutil.copyfile(source, place)


def _plan_top(folder) -> str:
    """-> the folder of the whole feature or stage that holds the plan FOLDER: the one right below the work folder; "" when FOLDER is in none."""
    path = os.path.abspath(folder) if folder else os.sep
    while os.path.basename(os.path.dirname(path)) != WORK_DIR:
        if path == (path := os.path.dirname(path)):
            return ""
    return path


def _keep_plan(top, upper) -> None:
    """Bring the plan files an architect session wrote in UPPER to the plan folder TOP, and remove those it removed there. Any other file is dropped."""
    for folder, _dirs, names in os.walk(upper):
        for name in names:
            if name not in SANDBOX_PLAN_FILES and not re.match(SANDBOX_PLAN_FILE_RE, name):
                continue
            source, place = os.path.join(folder, name), os.path.join(top, os.path.relpath(folder, upper), name)
            info = os.lstat(source)
            if stat.S_ISREG(info.st_mode):
                os.makedirs(os.path.dirname(place), exist_ok=True)
                shutil.copyfile(source, place)
            elif stat.S_ISCHR(info.st_mode) and info.st_rdev == 0 and os.path.isfile(place):  # how a layer records a removed file
                os.remove(place)


def _roots(box) -> list[str]:
    """-> the project folders of the session: the parent of each work folder it reads and the folder of the main checkout."""
    found = [os.path.dirname(os.path.abspath(d)) for d in box.read_dirs if os.path.basename(os.path.normpath(d)) == WORK_DIR]
    common = sandbox_git.common_of(os.path.abspath(box.worktree))
    return list(dict.fromkeys([*found, *([os.path.dirname(common)] if common else [])]))


def _session_dirs(mounts, box, writable) -> None:
    """The folders the session was given. The settings and hooks in the home of its program are read-only, so it cannot switch its own rules off.
    WRITABLE: whether it may change the files of its worktree."""
    worktree = os.path.abspath(box.worktree)
    mounts.bind(RO, [d for d in box.read_dirs if not sandbox_git.inside(os.path.abspath(d), worktree)])
    mounts.bind(RW if writable else RO, [worktree])
    mounts.bind(RW, [box.outdir, box.job_home, *box.logs])
    mounts.bind(RO, box.read_only)


def _workers() -> list[str]:
    """-> the bwrap options that cap the workers of a test run inside. It takes them from a pool of its own in the private /tmp, by the free memory of the
    host as any run: a session that could write the lock files of the shared pool could stop every other test run."""
    return [word for name in TEST_WORKER_ENV_NAMES for word in ("--setenv", name, str(SANDBOX_TEST_WORKERS))]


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
            raise sandbox_git.SandboxError("a process of the session did not end")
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
    return SANDBOX_TMP_DIR if any(sandbox_git.inside(parent, os.path.realpath(p)) for p in writable) else parent


class Scope(NamedTuple):
    """What a session may change of its worktree: the checkouts FOUND there, whether it may write (WRITABLE) and commit, whether that is the main checkout
    (IN_PLACE), and the folders CLOSED to it."""

    found: list[sandbox_git.Checkout]
    writable: bool
    in_place: bool
    closed: list[str]


def _scope(box, worktree, roots) -> Scope:
    found = sandbox_git.checkouts(worktree, roots)
    linked = bool(found) and found[0].linked
    in_place = bool(found) and not linked and sandbox_main.commits(box.agent, worktree)
    if linked:
        return Scope(found, writable=True, in_place=False, closed=[])
    closed = [os.path.join(worktree, name) for name in SANDBOX_MAIN_READ_ONLY] if in_place else [worktree]
    return Scope(found, writable=in_place, in_place=in_place, closed=closed)


def _unpopulated(worktree) -> list[str]:
    """-> the folders of the submodules of WORKTREE that hold no `.git` yet, read-only for the session: a `.git` it plants there would be a repo git runs."""
    folders = (os.path.join(worktree, path) for path in gitx.gitlinks(worktree))
    return [p for p in folders if not os.path.lexists(os.path.join(p, sandbox_git.DOT_GIT)) and not os.path.islink(p)]


@contextlib.contextmanager
def entered(box, dial: net_filter.Dial = asyncio.open_connection) -> Generator[Start]:
    """The start of the command of BOX inside its sandbox. When it is over, in this order: every process in it has ended, the `.git` entries the
    session made are gone, its report, listed outputs and plan files are in their place, and its new commits are on their branches. A session in the main
    checkout whose agent has no commit to make there (sandbox_main.commits) can change no other file of it and leaves its branch alone.
    Its network is the filter to the hosts of BOX (net_filter); DIAL opens a connection to one of them.
    Raises SandboxError when the session left a branch the pipeline does not take over."""
    worktree = os.path.abspath(box.worktree)
    read_end, write_end = os.pipe()
    with (
        open(read_end, "rb", buffering=0) as info,
        open(write_end, "wb", buffering=0) as told,
        tempfile.TemporaryDirectory(prefix="sandbox-", dir=private_parent((box.worktree, box.scratch))) as private,
        net_filter.filtered(box.hosts, box.proxy_env, dial) as net,
    ):
        mounts, roots = Mounts(), _roots(box)
        scope = _scope(box, worktree, roots)
        changed = scope.found if scope.writable else []
        strays = sandbox_git.Strays(worktree, changed, scope.closed, bare=scope.in_place)
        _system(mounts, box.home)
        _toolchain(mounts, box, roots)
        _project_files(mounts, box, roots)
        _session_dirs(mounts, box, scope.writable)
        mounts.bind(RO, [p for p in strays.before if not os.path.islink(p)])
        guard = sandbox_main.hook_guard(worktree, scope.found[0].common) if scope.in_place else sandbox_main.HookGuard(worktree)
        files, plan = _own_files(box, scope.closed), _plan_top(box.plan_folder)
        scratch = os.path.abspath(box.scratch)
        uppers = _layers(mounts, {*map(os.path.dirname, files), *filter(None, (scratch, plan))}, private)
        boxes = _git(mounts, box, private, scope.found)
        _git_settings(mounts, box, private)
        shut = [*(sandbox_main.shut(scope.closed, guard) if scope.in_place else []), *_unpopulated(worktree)]
        kept = [*strays.before, *(os.path.join(c.path, sandbox_git.DOT_GIT) for c in changed), *scope.closed]
        with sandbox_main.present(shut), sandbox_git.marked(changed, (worktree, scratch), os.path.basename(private), kept):
            mounts.bind(RW, guard.pinned)
            mounts.bind(RO, shut)
            mounts.cover(net_filter.unix_sockets())
            options = [*_workers(), "--info-fd", str(told.fileno()), "--chdir", worktree, "--", *net.words]
            try:
                yield Start([*_command(mounts, box.home), *options], (told.fileno(), *net.fds))
            finally:
                told.close()
                _wait_for_end(info)
                strays.clear()
                guard.check()
                _keep(files, uppers)
                _keep_plan(plan, uppers.get(plan, ""))
                for git in boxes if scope.writable else ():
                    git.take_over()


@contextlib.contextmanager
def unboxed(_outdir) -> Generator[Start]:
    """The start of a run with no sandbox."""
    yield Start([])


def output_files(env) -> list[str]:
    """-> the listed output files the driver names in ENV."""
    return [p for p in (env or {}).get(ENV_OUTPUT_FILES, "").split(os.pathsep) if p]


def starter(sandbox, cmd, worktree, env, home, reads, own, hosts=()) -> Callable[[str], AbstractContextManager[Start]]:
    """-> the context factory of one run, called with the output dir of each attempt: SANDBOX (entered) with the Box of the run, or unboxed when it is None.
    ENV: the environment of the session with the scratch dir and the report. READS: (the folders, the files) the session only reads.
    OWN: (the private home of the agent program, the names of the logs its hooks append to there).
    HOSTS: the API hosts of its provider, the only ones it reaches."""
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
            agent=env.get(ENV_AGENT_KIND, ""),
            reports=[p for p in (env.get(ENV_REPORT_FILE, ""), *env.get(ENV_REPORT_FILES, "").split(os.pathsep)) if p],
            plan_folder=env.get(ENV_PLAN_FOLDER, ""),
            outputs=output_files(env),
            read_dirs=reads[0],
            read_only=reads[1],
            job_home=own[0],
            logs=[os.path.join(own[0], name) for name in own[1]],
            path=env.get("PATH", ""),
            hosts=hosts,
        )
    )


def trial(folder, isolation) -> tuple[list[str], list[str]]:
    """-> (a command that writes two files in a sandbox with the options ISOLATION and every kind of mount a session uses, where the files land).
    FOLDER: an empty folder for it."""
    home, mounts = os.path.expanduser("~"), Mounts()
    _system(mounts, home)
    shown, upper, work, bound = places = [os.path.join(folder, name) for name in ("shown", "upper", "work", "bound")]
    for place in places:
        os.mkdir(place)
    mounts.layer(shown, upper, work)
    mounts.bind(RW, [bound])
    command = [*_command(mounts, home, isolation), "--", "touch", os.path.join(shown, "a"), os.path.join(bound, "b")]
    return command, [os.path.join(upper, "a"), os.path.join(bound, "b")]
