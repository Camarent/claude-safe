"""vibe_guard: confinement of a Mistral Vibe session to its job worktree.

- confine(worktree, home): writes the job config (TOML) under the job scratch dir (ENV_SCRATCH_DIR), never under the user's ~/.vibe.
  The config denies outside-workdir access, drops the project context and auto-allows bash; a process_start hook and a pre_tool hook are wired.
- enabled_tools(agent_tools) maps the agent frontmatter tools (Claude names) to Vibe tool names through VIBE_TOOL_MAP; unmapped tools are dropped.
- add_dirs(home): the practices folder, passed with --add-dir (read-only: every write outside the worktree and scratch is denied).
- diff_check(worktree, base, allowed_paths, allow_claude): post-run violations of the job diff.
- check and hook_main live in vibe_confine (the bash and write rules); they are re-exported here.
"""

import contextlib
import json
import os
import re
import shlex
import shutil
import stat
import sys
import tempfile
import threading
from typing import NamedTuple

from . import gitx
from .agent_sandbox import private_parent
from .configuration import AGENT_TOOL_TIMEOUT_S, ENV_SCRATCH_DIR, VIBE_TOOL_MAP
from .configuration.pipeline_src import LEGACY_PIPELINE_SRC_DIR, PIPELINE_SRC_DIR
from .configuration.vibe_guard import CONFINED_OUTSIDE_POLICY, SANDBOX_ARG, SANDBOX_OUTSIDE_POLICY
from .turn_caps import warn_turn
from .util import split_fence
from .vibe_confine import AGENT_ARG, PIPELINE_READ_DIRS, READ_ARG, REPORT_ARG, check, hook_main
from .vibe_confine_rules import under
from .vibe_log import HOOK_LOGS
from .vibe_outputs import OUTPUT_ARG
from .vibe_sign_in import session_files

__all__ = [  # check and hook_main are re-exported: callers reach the hook rules through vibe_guard
    "add_dirs",
    "check",
    "confine",
    "diff_check",
    "enabled_tools",
    "frontmatter_tools",
    "hook_main",
    "report_verdict_ok",
]


VIBE_CONFIG_DIR = "vibe-home-"  # prefix of the private Vibe home of one session: a new dir each time, because sessions share the scratch dir
VIBE_CONFIG_NAME = "config.toml"
VIBE_HOME_ENV = "VIBE_HOME"  # env var vibe reads its config dir from
VIBE_HOOKS_NAME = "hooks.toml"  # the file Vibe reads hooks from: <VIBE_HOME>/hooks.toml, never config.toml (its reference: hooks)
VIBE_KEY_FILE = ".env"  # where Vibe keeps the API key in its home; the job home gets a link to the user's file (this code never reads the key)
VIBE_HOME_DIR = ".vibe"  # the user's Vibe home: the job config never goes there
REPORT_RE = re.compile(r"^report-.*\.md$")
VERDICT_START = "VERDICT:"


class OwnReport(NamedTuple):
    """What the guard knows of a session: its report file ("" for none), the agent that writes it, whether it runs inside agent_sandbox
    (vibe and the guard then leave the paths of a bash call to the mounts), its turn cap, and whether it works on the browser sign-in
    (vibe_sign_in): it then gets no API key, as Vibe would not use it."""

    path: str = ""
    agent: str = ""
    sandboxed: bool = False
    turns: int = 0  # the turn cap the session is warned of; 0: no cap, no warning
    signed_in: bool = False


NO_REPORT = OwnReport()


def enabled_tools(agent_tools) -> list[str]:
    """-> the Vibe tool names for the agent frontmatter tools list, in order, without duplicates; unmapped tools (Task, Glob, ...) are dropped."""
    out = []
    tool_map = dict(VIBE_TOOL_MAP)  # the one map: the VIBE_TOOL_MAP setting
    for t in agent_tools:
        v = tool_map.get(t)
        if v and v not in out:
            out.append(v)
    return out


def frontmatter_tools(role_file) -> list[str]:
    """-> the `tools:` list of an agent role file (YAML frontmatter between the first two `---` lines); [] when there is none."""
    with open(role_file, encoding="utf-8") as f:
        text = f.read()
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return []
    # a fence line with surrounding spaces (`--- `) closes the block as a plain `---`, as before
    fence, _ = split_fence("\n".join("---" if line.strip() == "---" else line for line in lines))
    if not fence and not any(line.strip() == "---" for line in lines[1:]):
        fence = lines[1:]  # no closing fence: the scan runs to the end of the file, as before
    for line in fence:
        if line.startswith("tools:"):
            return [t.strip() for t in line[len("tools:") :].split(",") if t.strip()]
    return []


def add_dirs(home=None) -> list[str]:
    """-> the dirs given to vibe --add-dir: the pipeline home's practices and tools folders (PIPELINE_READ_DIRS, next to the tools that run; HOME is the user's home and is not used:
    `~/practices` does not exist, the folder is `~/.claude/practices`), read-only for the session."""
    return list(PIPELINE_READ_DIRS)


def _toml_str(s) -> str:
    """A TOML basic string for S (JSON string escapes are valid TOML escapes)."""
    return json.dumps(s)


def _config_text(sandboxed=False) -> str:
    """-> the job config TOML: outside-workdir deny (ask when SANDBOXED: the mounts bound the call), no project context, bash auto-allowed. The hooks are in hooks.toml (_hooks_text): Vibe does not read them from here."""
    return "\n".join(
        [
            "# job config written by vibe_guard.confine: one per session, in its private Vibe home",
            f"outside_workdir = {_toml_str(SANDBOX_OUTSIDE_POLICY if sandboxed else CONFINED_OUTSIDE_POLICY)}",
            "include_project_context = false",
            "# a call that needs an approval runs instead of being refused (headless Vibe cannot ask); the pre_tool hook (hooks.toml) and outside_workdir = deny still bound every call",
            'default_approval_policy = "auto-approve"',
            "enable_auto_approve = true",
            "# the connectors of the user's Mistral account (mail, documents) are not for a session",
            "enable_connectors = false",
            "# bash is auto-allowed here; the pre_tool hook (hooks.toml) checks shell redirects, git and test runs, and outside_workdir = deny bounds every other shell write (cp, tee, rm, sed -i, ...);",
            "# LIMIT: a file an interpreter writes (python3 -c open(...)) is not checked by the hook.",
            "",
            "[tools.bash]",
            'permission = "always"',
            "# the limit of an agent's shell call: above the one of cs-qrun, which covers its wait for test workers",
            f"default_timeout = {AGENT_TOOL_TIMEOUT_S}",
            f"max_timeout_seconds = {AGENT_TOOL_TIMEOUT_S}",
            "",
        ]
    )


def _hooks_text(worktree, scratch, state, max_denials, mark, own=NO_REPORT, read="", outputs=()) -> str:
    """-> hooks.toml: the pre_tool guard (strict: a failing hook blocks the call), the session start, the approval notice and the stop once MAX_DENIALS calls were blocked.
    OWN: the report path the pre_tool guard lets Vibe write ('' for none) and the session's agent, passed as the named arguments REPORT_ARG and AGENT_ARG.
    READ: the project work dir the pre_tool guard lets a recursive read reach ('' for none), passed as the named argument READ_ARG.
    Fields as Vibe's reference gives them: name, type, command, match, strict."""
    args = (worktree, scratch, state)

    def hook(name, kind, mode, extra=(), match=None, strict=False):
        lines = ["[[hooks]]", f"name = {_toml_str(name)}", f"type = {_toml_str(kind)}"]
        if match:
            lines.append(f"match = {_toml_str(match)}")
        if strict:
            lines.append("strict = true")
        lines += [f"command = {_toml_str(_hook_command(mode, *args, *extra))}", ""]
        return lines

    return "\n".join(
        [
            "# hooks of one session, written by vibe_guard.confine",
            "",
            *hook("pipeline-start", "session_start", "start", match="startup"),
            *hook(
                "pipeline-guard",
                "pre_tool",
                "pre-tool",
                extra=((f"{REPORT_ARG}{own.path}",) if own.path else ())
                + ((f"{READ_ARG}{read}",) if read else ())
                + tuple(f"{OUTPUT_ARG}{o}" for o in outputs)
                + ((f"{AGENT_ARG}{own.agent}",) if own.agent else ())
                + ((SANDBOX_ARG,) if own.sandboxed else ()),
                match="re:bash|process_start|write_file|edit",
                strict=True,
            ),
            *hook("pipeline-blocked", "notification", "notify", match="approval_requested"),
            *hook("pipeline-stop", "pre_llm", "pre-llm", extra=(str(max_denials), mark)),
            *(hook("pipeline-turns", "post_tool", "post-tool", extra=(str(warn_turn(own.turns)), str(own.turns))) if own.turns else ()),
        ]
    )


def _hook_command(mode, *args) -> str:
    """-> the shell command of a hook: `python3 -I -c` that puts the tools dir on sys.path and runs hook_main([mode, *args])."""
    tools = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = f"import sys; sys.path.insert(0, {tools!r}); from pipeline.vibe_confine import hook_main; sys.exit(hook_main(sys.argv[1:]))"
    return " ".join(shlex.quote(a) for a in (sys.executable, "-I", "-c", code, mode, *args))


def confine(worktree, home, scratch=None, max_denials=0, mark="vibe blocked", own=NO_REPORT, read="", outputs=()) -> str:
    """Writes the private Vibe home of one session (a new dir under the job scratch dir, for a sandboxed session under the temp dir) with its config and hooks and -> the config path; the caller removes dirname(path)
    when the run ends. SCRATCH is the job scratch dir the driver passes per job (env_extra); without it the process environment (ENV_SCRATCH_DIR) is read. Refuses a scratch dir
    under the user's Vibe home. MAX_DENIALS: the blocked calls after which the run stops (0: never), its answer starts with MARK. OWN: the one report path the
    pre_tool guard lets Vibe write outside the worktree ('' for none), and the session's agent: one that writes only its report gets no other write (report_guard). READ: the project work dir a recursive read may reach ('' for none; reads only).
    OUTPUTS: the work-folder files the task's Outputs line names, the only other writes outside the worktree the guard allows (vibe_confine.check)."""
    scratch = scratch or os.environ.get(ENV_SCRATCH_DIR, "")
    if not scratch:
        raise ValueError(f"{ENV_SCRATCH_DIR} is not set: the job config needs the job scratch dir")
    scratch = os.path.abspath(scratch)
    if under(scratch, os.path.join(os.path.abspath(home), VIBE_HOME_DIR)):
        raise ValueError(f"job scratch dir {scratch} is under the user Vibe home: refused")
    os.makedirs(scratch, exist_ok=True)
    # every session of the job can write the scratch dir, and nothing but the mounts stops a sandboxed one: its home is outside
    d = tempfile.mkdtemp(prefix=VIBE_CONFIG_DIR, dir=private_parent((worktree, scratch)) if own.sandboxed else scratch)
    for name in HOOK_LOGS:
        with open(os.path.join(d, name), "a", encoding="utf-8"):
            pass
    path = os.path.join(d, VIBE_CONFIG_NAME)
    with open(path, "w", encoding="utf-8") as f:
        f.write(_config_text(own.sandboxed))
    with open(os.path.join(d, VIBE_HOOKS_NAME), "w", encoding="utf-8") as f:
        f.write(
            _hooks_text(
                os.path.abspath(worktree),
                scratch,
                d,
                max_denials,
                mark,
                own._replace(path=os.path.abspath(own.path) if own.path else ""),
                os.path.abspath(read) if read else "",
                tuple(os.path.abspath(o) for o in outputs),
            )
        )
    if not own.signed_in:
        _link_key(d, home)
    return path


def _link_key(job_home, home) -> None:
    """Link the user's Vibe key file into the job's Vibe home: VIBE_HOME points at the job dir, so Vibe looks for its key there. The link is replaced on every run; no
    link when the user has no key file (Vibe then reports the missing key itself). This code never opens the file."""
    src = os.path.join(os.path.abspath(home), VIBE_HOME_DIR, VIBE_KEY_FILE)
    dst = os.path.join(job_home, VIBE_KEY_FILE)
    if not os.path.isfile(src):
        return
    tmp = f"{dst}.{os.getpid()}.{threading.get_ident()}"  # a unique name, then an atomic replace: sessions of one job dir may call this at once
    try:
        os.symlink(src, tmp)
        os.replace(tmp, dst)
    finally:
        if os.path.lexists(tmp):
            os.remove(tmp)


def read_only_files(job_home, home, signed_in=False) -> list[str]:
    """-> the files a sandboxed session reads and must not change: the settings and hooks of its Vibe home JOB_HOME, and its credential:
    the user's key file its link leads to, or the files of the sign-in when it is SIGNED_IN."""
    credential = session_files(job_home) if signed_in else [os.path.join(os.path.abspath(home), VIBE_HOME_DIR, VIBE_KEY_FILE)]
    return [*(os.path.join(job_home, name) for name in (VIBE_CONFIG_NAME, VIBE_HOOKS_NAME)), *credential]


def _make_writable_and_retry(func, path, _exc_info):
    """shutil.rmtree onerror: Vibe writes read-only plugin files and folders into its home; make the entry and its folder writable, then retry once."""
    for p in (os.path.dirname(path), path):
        if os.path.islink(p):  # chmod would change the file it leads to
            continue
        with contextlib.suppress(OSError):
            os.chmod(p, os.stat(p).st_mode | stat.S_IWUSR | stat.S_IXUSR)
    func(path)


def remove_home(session_home) -> None:
    """Removes the private Vibe home of a run, read-only entries included; an entry that stays is left (the run is over)."""
    shutil.rmtree(session_home, onerror=lambda f, p, e: _try(_make_writable_and_retry, f, p, e))


def _try(fn, *args) -> None:
    with contextlib.suppress(OSError):
        fn(*args)


def _is_report(p) -> bool:
    return bool(REPORT_RE.match(os.path.basename(p)))


def report_verdict_ok(path) -> bool:
    """True when the report file's first line starts with VERDICT:."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            first = f.readline()
    except OSError:
        return False
    return first.startswith(VERDICT_START)


def _allowed(p, allowed_paths) -> bool:
    return any(p == a or p.startswith(a.rstrip("/") + "/") for a in allowed_paths)


def changed_paths(worktree, base) -> list[str]:
    """-> the paths the job changed: diff against BASE plus every untracked file, git-ignored ones included."""
    diff = gitx.out(worktree, "diff", "--name-only", base).splitlines()
    untracked = gitx.out(worktree, "ls-files", "-o").splitlines()
    return sorted({p for p in diff + untracked if p})


def _claude_folder(p) -> str | None:
    """-> the protected folder (PIPELINE_SRC_DIR or LEGACY_PIPELINE_SRC_DIR) that holds P, None when none does: both names stay protected, whatever folders the worktree holds."""
    return next((s for s in (PIPELINE_SRC_DIR, LEGACY_PIPELINE_SRC_DIR) if p == s or p.startswith(s + "/")), None)


def _path_bad(root, p, ignored, allowed_paths, allow_claude) -> list[str]:
    """-> the violations of one changed path P of the worktree ROOT (empty when clean)."""
    if ".." in p.split("/"):
        return [f"dotdot: {p} has `..` and leaves the worktree"]
    real = os.path.join(root, p)
    bad = []
    if os.path.islink(real) and not under(os.path.realpath(real), root):
        bad.append(f"symlink: {p} points outside the worktree")
    folder = _claude_folder(p)
    if not allow_claude and folder is not None:
        bad.append(f"claude: {p} is under {folder}/ and was not allowed")
    if p in ignored:
        bad.append(f"ignored: {p} is git-ignored")
    if not _allowed(p, allowed_paths):
        bad.append(f"outside: {p} is not in the allowed set")
    if _is_report(p) and os.path.isfile(real) and not report_verdict_ok(real):
        bad.append(f"report: {p} first line does not start with {VERDICT_START}")
    return bad


def diff_check(worktree, base, allowed_paths, allow_claude=False) -> list[str]:
    """-> the violations of the job diff (empty when clean): paths outside ALLOWED_PATHS, agent-pipeline/ or .claude/ paths unless ALLOW_CLAUDE, git-ignored paths, `..` or a symlink out of the worktree, a report without VERDICT:.
    Caller contract: git-ignored files are violations, and the untracked list keeps them, so the caller must remove test caches (`__pycache__`, `*.pyc`) from the worktree before this check, or every job that ran a test fails."""
    root = os.path.abspath(worktree)
    try:
        changed = changed_paths(root, base)
    except RuntimeError as err:
        return [f"base: {base} cannot be diffed: {err}"]
    ignored = set(gitx.ignored(root, changed))
    bad = []
    for p in changed:
        bad.extend(_path_bad(root, p, ignored, allowed_paths, allow_claude))
    return bad
