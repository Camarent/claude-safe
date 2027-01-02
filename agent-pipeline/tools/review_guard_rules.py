"""review_guard rules: the path, git and redirect rules that review_guard.py used to hold (PATH_KEYS through in_scratch), moved unchanged.

review_guard.py imports every name defined here, so the hook entry and its tests keep their imports. This module never imports review_guard.
"""

import os
import re
import subprocess

from pipeline.configuration import (
    ENV_SCRATCH_DIR,
    HOST_AGENT_PREFIX,
    QRUN_WRAPPER,
    REPORT_INPUT_SUFFIX,
    REPORT_WRITE_CMD,
    SCRATCH_ENV,
    WORK_DIR,
    report_input_path,
)
from pipeline.qrun_chain import is_qrun, strip_prefix
from pipeline.run_place import tests_root

PATH_KEYS = {"Edit": "file_path", "Write": "file_path", "NotebookEdit": "notebook_path"}
DEST_ONLY = {"cp", "install", "rsync", "ln"}
WRITERS = {"rm", "mv", "cp", "touch", "rmdir", "ln", "chmod", "chown", "truncate", "install", "rsync", "patch"}  # mkdir is allowed anywhere (owner decision)
GIT_DENIED = {
    "commit",
    "add",
    "reset",
    "checkout",
    "switch",
    "stash",
    "clean",
    "rebase",
    "merge",
    "push",
    "restore",
    "branch",
    "tag",
    "worktree",
    "config",
    "update-ref",
    "cherry-pick",
    "revert",
    "am",
    "apply",
    "rm",
    "mv",
    "gc",
    "prune",
    "remote",
    "fetch",
    "pull",
    "symbolic-ref",
}
TOOLS_DENIED = {"commit.py", "wt.py"}  # the driver commits and resets, never the reviewer
NO_WORKTREE = os.sep + "review-guard-no-worktree"  # root of a reviewer session that has none: nothing but report files is writable
REVIEWER_AGENT = "reviewer"


def is_reviewer(agent_type):
    """True for `reviewer` and, for one release, its old generated copy `pl-reviewer` (HOST_AGENT_PREFIX).
    Other `*-reviewer` agents (pl-ux-reviewer) are not this one."""
    return isinstance(agent_type, str) and agent_type in (REVIEWER_AGENT, HOST_AGENT_PREFIX + REVIEWER_AGENT)


SHELL_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "(", "time"}
DENIED_HEADS = {"sudo", "doas"}
XARGS_READ_ONLY = {"ls", "cat", "head", "tail", "wc", "grep", "file", "stat", "test"}  # the only commands `xargs` may run
XARGS_VALUE_OPTS = {
    "-I",
    "-n",
    "-L",
    "-P",
    "-d",
    "-E",
    "-s",
    "-a",
    "-i",
    "-l",
    "--max-args",
    "--max-lines",
    "--max-procs",
    "--delimiter",
    "--arg-file",
    "--replace",
}
XARGS_BAD_ARGS = {"-C", "-o", "--output", "--compile", "-exec", "-delete"}  # flags that write or run something (file -C, sort -o)
FIND_DENIED = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf"}
LIST_WHEN_BARE = {"branch", "tag", "remote"}  # bare, these only list
UNDO_GIT = {"checkout", "restore"}  # allowed inside the job worktree: the way to restore after a mutation check
GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix", "--config-env"}
READONLY_GIT = {  # sub -> (words one of which must lead the args, other allowed options, words that allow positional arguments)
    "branch": (set(), {"--show-current", "-v", "-vv", "-a", "-r", "--all", "--remotes"}, {"-l", "--list", "--contains", "--merged", "--no-merged"}),
    "tag": (set(), {"-n"}, {"-l", "--list", "--contains", "--merged", "--no-merged"}),
    "remote": ({"-v", "--verbose", "show", "get-url"}, set(), {"show", "get-url"}),
    "stash": ({"list", "show"}, {"-p", "--patch", "--stat"}, {"list", "show"}),
    "worktree": ({"list"}, {"--porcelain", "-v", "--verbose", "-z"}, set()),
    "config": (
        {"--get", "--get-all", "--list", "-l", "--get-regexp"},
        {"--local", "--global", "--system", "--show-origin", "--null", "-z", "--name-only"},
        {"--get", "--get-all", "--get-regexp"},
    ),
}
UNKNOWN_CWD = os.sep + "review-guard-unknown-cwd"  # a `cd` whose target the guard cannot resolve: relative writes land outside the job worktree
GIT_REDIRECT_OPTS = {"--work-tree", "--git-dir", "--namespace"}
GIT_REDIRECT_CONFIG = re.compile(r"^(?:-c)?\s*core\.(?:worktree|gitdir)\b", re.I)  # `-c core.worktree=X` moves git like --work-tree
GIT_CMD_CONFIG = re.compile(
    r"^\s*(?:core\.(?:fsmonitor|sshcommand|pager|editor|hookspath|askpass|worktree|gitdir)|credential(?:\..*)?\.helper|pager\..*|diff\.external|gpg\..*program)$",
    re.I,
)  # `-c` keys that run a command
CONFIG_SCOPE_OPTS = {"--local", "--global", "--system", "--show-origin", "--null", "-z", "--name-only"}  # may precede the lead word of `git config`
GIT_EXPORT = re.compile(r"\bexport\s+GIT_\w+=")
GIT_ENV = re.compile(r"^GIT_\w+=")
TARGET_DIR_CMDS = {"cp", "install", "ln"}  # `-t DIR` names the destination
REDIRECT = re.compile(r"^(?:\d*|&)>>?\|?(.*)$")
DEVNULL = "/dev/null"
REPORT_PLACE_WHY = (
    "{path} is in the wrong folder: nothing reads a report there. Write your report input to {source} with your file tool (that path is allowed), "
    "then run `{command}`."
)
GIT_BIN = "git"  # probes the worktree layout for main_checkout_why
GIT_TIMEOUT = 10  # seconds; a stuck git must not hang the hook


def under(path, root):
    return path == root or path.startswith(root + os.sep)


def is_report(real):
    """The reviewer's own report: <...>/.work/<stage>/reports/<file>; a phase stage is deeper (.work/<feature>/phases/<NN-x>/reports/<file>)."""
    parts = real.split(os.sep)
    return WORK_DIR in parts[:-3] and parts[-2] == "reports"


def is_fix_report(real):
    """The fixer's own report: <...>/.work/<stage>/fixes/fix-<id>.md. The fixer keeps it in the main checkout while it repairs a job worktree;
    a reviewer has no such file (is_report)."""
    parts = real.split(os.sep)
    return WORK_DIR in parts[:-3] and parts[-2] == "fixes" and re.fullmatch(r"fix-[\w.-]+\.md", parts[-1]) is not None


def resolve(tok, cwd):
    return os.path.realpath(os.path.join(cwd, os.path.expanduser(tok)))


def malformed(data):
    if not isinstance(data, dict) or not isinstance(data.get("tool_input"), dict):
        return "review_guard: hook input must be an object with an object tool_input; the call cannot be checked."
    if not isinstance(data.get("tool_name"), str):
        return "review_guard: `tool_name` must be a string; the call cannot be checked."
    if data.get("cwd") is not None and not isinstance(data.get("cwd"), str):
        return "review_guard: `cwd` must be a string; the call cannot be checked."
    return ""


def outside(why_path, root):
    s = scratch_dir(root)
    where = (
        f"the stage scratch dir {s} (env {ENV_SCRATCH_DIR} or {SCRATCH_ENV})"
        if s
        else f"the stage scratch dir (env {ENV_SCRATCH_DIR} or {SCRATCH_ENV}; none set)"
    )
    return f"Reviewer sessions may write only inside the job worktree {root} or {where}; {why_path} is outside both. Write scratch files under {s or 'the stage scratch dir'}; edit the job worktree only, never the main checkout or another folder."


def misplaced_report_why(path, cwd, report):
    """-> deny text when PATH (a file the Edit/Write tool names) has the name of the session's own report file REPORT or of its input file, but is in any
    other folder: the text names the right path. '' otherwise."""
    real = resolve(path, cwd)
    own = [os.path.realpath(p) for p in (report, report_input_path(report))] if report else []
    if real in own or os.path.basename(real) not in map(os.path.basename, own):
        return ""
    return REPORT_PLACE_WHY.format(path=path, source=report_input_path(report), command=REPORT_WRITE_CMD)


def main_scratch_write(real, top, main, common):
    """True when REAL (already resolved) is under the stage scratch dir named by ENV_SCRATCH_DIR alone (TMPDIR does not count), and that dir is strictly
    inside the main checkout MAIN of the linked worktree TOP, outside its git folder COMMON. An unset, empty, root or worktree-holding value allows
    nothing (real_scratch); so does the main checkout itself, its git folder or a folder in it."""
    s = real_scratch(os.environ.get(ENV_SCRATCH_DIR, ""), top)
    return bool(s) and under(s, main) and s != main and not under(s, common) and under(real, s)


def main_checkout_why(path, cwd):
    """Deny text when PATH (a file the Edit/Write tool names) is in the main checkout of the linked worktree CWD is in, outside that worktree; '' otherwise
    (never raises). The stage scratch dir (ENV_SCRATCH_DIR) is the one main-checkout folder a dev may write to (main_scratch_write)."""
    try:
        out = subprocess.run(
            [GIT_BIN, "-C", cwd, "rev-parse", "--git-dir", "--git-common-dir", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    if out.returncode != 0:
        return ""
    try:
        git_dir, common, top = (os.path.realpath(os.path.join(cwd, x)) for x in out.stdout.splitlines())
    except ValueError:  # git printed other than the three lines the three options give
        return ""
    if git_dir == common:  # the main checkout itself: nothing to redirect
        return ""
    main = os.path.dirname(common)
    real = resolve(path, cwd)
    if (
        under(real, top)
        or not under(real, main)
        or is_report(real)
        or is_fix_report(real.removesuffix(REPORT_INPUT_SUFFIX))  # both reports live in the main checkout's .work/ by design
        or main_scratch_write(real, top, main, common)
    ):
        return ""
    rel = os.path.relpath(real, main)  # the same file, as a path inside the worktree
    return (
        f"Edit the job worktree, not the main checkout: {path} is in {main}, outside this worktree {top}. "
        f"Use the worktree-relative path {rel} (under {top}) instead."
    )


def file_verdict(tool, tool_input, root):
    key = PATH_KEYS[tool]
    p = tool_input.get(key)
    if not isinstance(p, str) or not p:
        return f"review_guard: `{key}` must be a non-empty string; the call cannot be checked."
    real = resolve(p, root)
    return "" if under(real, root) or is_report(real) or in_scratch_write(real, root) else outside(p, root)


def target_ok(tok, cwd, root):
    """A write target is fine when it is /dev/null or resolves under the job worktree or the stage scratch dir (no variables or substitutions)."""
    if tok == DEVNULL:
        return True
    if re.search(r"[$`*?]", tok):
        return False
    real = resolve(tok, cwd)
    return under(real, root) or in_scratch_write(real, root)


def test_run_why(h, cwd, root):
    """-> deny reason when the command words H run qrun outside the job worktree ROOT, else ''. A mutation is an edit in ROOT, so a test run from another
    folder tests other code and proves nothing, unless the command itself names ROOT as its place (run_place.tests_root). '' for a reviewer session with no
    worktree: it has nothing to mutate."""
    words = strip_prefix(list(h))[0]
    if under(cwd, root) or not os.path.isdir(root) or not is_qrun(" ".join(words)) or tests_root(words, root):
        return ""
    return (
        "Run tests in the job worktree: this run starts in another folder and would test other code than the one you mutated. "
        f"Use `cd {root} && {QRUN_WRAPPER} -- <test command>`."
    )


def report_target(tok, cwd):
    """True when TOK (a redirect target) is the reviewer's own report file (is_report), as the Write tool allows."""
    return not re.search(r"[$`*?]", tok) and is_report(resolve(tok, cwd))


def in_scratch_write(real, root):
    """True when REAL (already resolved) is under the stage scratch dir (scratch_dir); an unset or root dir, or one holding the job worktree, allows nothing."""
    s = scratch_dir(root)
    return bool(s) and under(real, s)


def moves_git(args, i):
    """True when the option at ARGS[i] points git elsewhere (--work-tree/--git-dir/--namespace, `-c core.worktree=X`)."""
    a = args[i]
    if a.split("=")[0] in GIT_REDIRECT_OPTS or a.startswith("--config-env") or GIT_REDIRECT_CONFIG.match(a):
        return True
    return a == "-c" and i + 1 < len(args) and bool(GIT_REDIRECT_CONFIG.match(args[i + 1]))


def after_option(args, i):
    """Index of the word after the leading git option at ARGS[i] (an option in GIT_VALUE_OPTS also takes the next word as its value)."""
    return i + (2 if args[i] in GIT_VALUE_OPTS else 1)


def runs_command(args):
    """True when a leading `-c key=val` / `--config-env` option of git ARGS makes git run a command or move (fsmonitor, sshCommand, pager, `!` alias, ...)."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        a = args[i]
        if a.startswith("--config-env"):
            return True
        if a == "-c" or (a.startswith("-c") and not a.startswith("--")):
            val = args[i + 1] if a == "-c" and i + 1 < len(args) else a[2:]
            key, _, v = val.partition("=")
            if GIT_CMD_CONFIG.match(key) or (key.lower().startswith("alias.") and v.lstrip().startswith("!")):
                return True
        i = after_option(args, i)
    return False


def git_split(args, cwd):
    """-> (subcommand, its args, cwd after any -C, True when --work-tree/--git-dir/--namespace points git elsewhere)."""
    i, moved = 0, False
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "-C" and i + 1 < len(args):
            cwd = resolve(args[i + 1], cwd)
        moved = moved or moves_git(args, i)
        i = after_option(args, i)
    sub, rest = (args[i], args[i + 1 :]) if i < len(args) else ("", [])
    return sub, rest, cwd, moved


def config_args(rest):
    """-> REST of `git config` without the scope options that may precede the lead word; one bare key (a plain read) becomes `--get KEY`."""
    rest = [a for a in rest if a not in CONFIG_SCOPE_OPTS] or rest[:1]
    return ["--get", *rest] if len(rest) == 1 and not rest[0].startswith("-") else rest


def readonly_git(sub, rest):
    """True when `git SUB REST` is exactly a read-only form (list/show); any other option or word denies."""
    if sub not in READONLY_GIT:
        return False
    if not rest:
        return sub in LIST_WHEN_BARE
    lead, opts, pos = READONLY_GIT[sub]
    if sub == "config":
        rest = config_args(rest)
    return readonly_form(lead, opts, pos, rest)


def readonly_form(lead, opts, pos, rest):
    """-> True when REST (the words after SUB, non-empty) is the allowed lead word, options and positionals only."""
    if (rest[0] not in lead) if lead else not rest[0].startswith("-"):
        return False
    if any(a.startswith("-") and a not in lead | opts | pos for a in rest):
        return False
    words = [a for a in rest[1:] if not a.startswith("-")] if lead else [a for a in rest if not a.startswith("-")]
    return not words or bool(pos & set(rest))


def git_allowed(sub, rest, cwd, root, moved):
    """True for an undo inside ROOT (git not pointed elsewhere) or a read-only form."""
    if sub in UNDO_GIT and not moved and under(cwd, root) and (sub == "restore" or "--" in rest):
        return True
    return readonly_git(sub, rest)


def git_verdict(args, cwd, root, env_moved=False):
    """args: tokens after `git`. -> deny reason or ''."""
    sub, rest, cwd, moved = git_split(args, cwd)
    if runs_command(args):
        return "Reviewer sessions may not use `git --config-env` or `-c` with a key that runs a command."
    if any(a.startswith("--output") for a in rest):
        return "Reviewer sessions may not use `--output`: it writes a file."
    if git_allowed(sub, rest, cwd, root, moved or env_moved):
        return ""
    if sub in GIT_DENIED:
        return f"Reviewer sessions may not run `git {sub}` here: undo a mutation with `git checkout -- <paths>` inside the job worktree; the driver resets it after you."
    return ""


def redirect_verdict(words, cwd, root):
    """-> deny reason when a redirect in WORDS (quotes kept: a quoted `>` is an argument) writes outside ROOT, else ''."""
    for i, w in enumerate(words):
        m = REDIRECT.match(w)
        if m and w != "2>&1" and not re.match(r"^\d*>&\d+$", w):
            tgt = (m.group(1) or (words[i + 1] if i + 1 < len(words) else "")).strip("'\"")
            if not (target_ok(tgt, cwd, root) or report_target(tgt, cwd)):
                return outside(f"the redirect target `{tgt}`", root)
    return ""


def target_dir(args):
    """-> the value of `-t DIR`, `-tDIR`, `-rt DIR` or `--target-directory[=]DIR` in ARGS, else ''."""
    for i, a in enumerate(args):
        if a.startswith("--target-directory="):
            return a.split("=", 1)[1]
        if a == "--target-directory" or (a.startswith("-") and not a.startswith("--") and a.endswith("t")):
            return args[i + 1] if i + 1 < len(args) else ""
        if a.startswith("-t") and not a.startswith("--"):
            return a[2:]
    return ""


def _without_redirects(args):
    """-> ARGS without the output redirects (`2>/dev/null`, `> file`); redirect_verdict judges their targets."""
    out, i = [], 0
    while i < len(args):
        m = REDIRECT.match(args[i])
        if not m:
            out.append(args[i])
        elif not m[1]:  # `2> file`: the target is the next word
            i += 1
        i += 1
    return out


def cd_target(args, cwd):
    """-> cwd after `cd ARGS` (an output redirect moves nothing); UNKNOWN_CWD for a bare cd, `cd -`, options, `~`, variables or substitutions."""
    args = _without_redirects(args)
    if len(args) != 1 or args[0].startswith(("-", "~")) or re.search(r"[$`]", args[0]):
        return UNKNOWN_CWD
    return resolve(args[0], cwd)


def real_scratch(d, root):
    """-> the real path of scratch dir D, or '' when D is empty, the filesystem root, or holds the job worktree ROOT (too broad to trust)."""
    real = os.path.realpath(d) if d else ""
    return "" if real in ("", os.sep) or under(root, real) else real


def scratch_dir(root):
    """-> the real stage scratch dir for redirects and Edit/Write: env ENV_SCRATCH_DIR when set (even empty), else SCRATCH_ENV (TMPDIR)."""
    val = os.environ[ENV_SCRATCH_DIR] if ENV_SCRATCH_DIR in os.environ else os.environ.get(SCRATCH_ENV, "")
    return real_scratch(val, root)


def in_scratch(tok, cwd, root):
    """True when TOK resolves (symlinks and `..` resolved) under the stage scratch dir or under TMPDIR, where mktemp writes; no variables, globs or substitutions."""
    if re.search(r"[$`*?]", tok):
        return False
    real = resolve(tok, cwd)
    dirs = (scratch_dir(root), real_scratch(os.environ.get(SCRATCH_ENV, ""), root))
    return any(s and under(real, s) for s in dirs)
