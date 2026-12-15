"""vibe_confine: the bash and file-write rules of a Mistral Vibe job session.

- check(data, worktree, scratch): the pre_tool verdict, '' to allow or the deny reason. hook_main runs it as the hook process.
- _bash_reason and _write_reason: the rules check applies; the git rules and the shell-word split (segments_of, argv_of) live in vibe_git.
"""

import glob
import json
import os
import re
import shlex
import sys

from .configuration import PRACTICES_DIR, TOOLS_DIR
from .vibe_confine_rules import (
    CD_JOINERS,
    CD_SEGMENT_RE,
    DEV_NULL,
    FIND_ACTIONS,
    FIND_EXPRESSION_START,
    FIND_GLOBAL_PREFIXES,
    FIND_LINK_OPTIONS,
    GREP_VALUE_LETTERS,
    GREP_VALUE_LONG,
    RECURSIVE_GREPS,
    RECURSIVE_OPT_RE,
    REDIRECT_RE,
    REDIRECT_WORD_RE,
    TREE_READERS,
    _all_files,
    _apply_edits,
    _cd_to_cwd,
    _grep_parts,
    _plain_redirects,
    _reads_only,
    _redirect_path,
    _relative_forms,
    _relative_operand,
    _relative_redirect_reason,
    _relative_write_reason,
    _rewrite_segment,
    _runner_reason,
    _same_words,
    _under,
    _without_recursion,
    _without_redirect_words,
    quoted_words,
    rewrite_command,
)
from .vibe_deny import CD_EXAMPLE, RECURSIVE_ALLOWED_FORM, RETRY_MARK, _recursive_deny, _retryable
from .vibe_git import (
    argv_of,
    env_config_reason,
    git_reason,
    is_git_call,
    segments_of,
    shell_c_body,
    split_with_separators,
    unquoted_text,
)
from .vibe_log import (
    BLOCKED_LOG,
    CALLS_LOG,
    _append,
    _log_blocked,
    _record_blocked,
    _record_call,
    _refused_before,
    _rows,
    refused_calls,
    stop_reason,
)
from .vibe_outputs import output_allowed, outputs_arg, spelled_refusal

__all__ = [  # the re-exports: callers reach the rewrite rules through vibe_confine
    "RECURSIVE_GREPS",
    "RECURSIVE_OPT_RE",
    "REDIRECT_WORD_RE",
    "GREP_VALUE_LETTERS",
    "GREP_VALUE_LONG",
    "DEV_NULL",
    "CD_SEGMENT_RE",
    "CD_JOINERS",
    "_under",
    "_grep_parts",
    "_without_recursion",
    "_all_files",
    "_relative_operand",
    "_rewrite_segment",
    "_relative_forms",
    "_apply_edits",
    "_same_words",
    "_cd_to_cwd",
    "rewrite_command",
    "CD_EXAMPLE",  # the deny-text names: vibe_deny.py, re-exported for the refusal tests
    "RECURSIVE_ALLOWED_FORM",
    "RETRY_MARK",
    "_recursive_deny",
    "_retryable",
    "BLOCKED_LOG",  # the log and state names: vibe_log holds them, vibe_confine re-exports them for its callers
    "CALLS_LOG",
    "_append",
    "_rows",
    "_record_call",
    "_record_blocked",
    "_log_blocked",
    "_refused_before",
    "refused_calls",
    "stop_reason",
]

WRITE_TOOLS = ("file_system.write_file", "file_system.edit")  # Vibe tools that write a file (the tool_input path key is PATH_KEYS)
BASH_TOOLS = (
    "file_system.bash",
    "process_start",
)  # the pre_tool `tool_name` of a shell command: Vibe sends the qualified name (its reference: hooks, wire protocol)
PATH_KEYS = ("path", "file_path")
GLOB_OR_BRACE_RE = re.compile(r"[*?\[{]")  # a shell pattern or brace list the guard does not expand: its operand is not checked as a literal path
LS_RECURSIVE_RE = re.compile(r"^(--recursive|-[A-Za-z]*R[A-Za-z]*)$")
BRACE_LIST_RE = re.compile(r"\{[^{}\s]*(?:,|\.\.)[^{}\s]*\}")  # a brace list bash expands (`{a,b}`, `{a..b}`)
RECURSIVE_READ_CMD_RE = re.compile(r"(?:^|[\s;&|(])(grep|ls)\b[^;&|]*\s(?:-[A-Za-z]*[rR][A-Za-z]*|--recursive|--dereference-recursive)\b")
SHELL_DIR_RE = re.compile(
    r"(?:^|[\s;&|(){}])(?:cd|pushd|popd)(?=[\s;&|(){}]|$)"
)  # a word that moves the shell: a recursive grep after it may read outside the worktree
BELOW_SHELL_RE = re.compile(
    r"[(){}`]|(?<![&<>])&(?![&>])"
)  # a group, subshell or background job, read from unquoted_text: a cd inside it may not reach the next command; `&&`, `>&` and `<&` are not background jobs. A pipe or `||` is checked per cd in _segment_cwds
PIPE_OPS = ("|", "||")  # the operators that run the cd beside them in a pipeline or as a fallback: the shell dir may not carry on past them
REPORT_ARG = "report="  # the pre-tool hook's named argument carrying the report path: `report=<path>` (not a positional slot)
READ_ARG = "read="  # the pre-tool hook's named argument carrying the project work dir: `read=<dir>`, a read root for recursive reads only (writes stay denied)
PIPELINE_READ_DIRS = (
    PRACTICES_DIR,
    TOOLS_DIR,
)  # the pipeline home a read-only session may read: the guidelines and the tools (vibe --add-dir); writes there stay denied
CD_NAMES = ("cd", "pushd", "popd")  # the shell words that move the shell's directory


def _write_reason(path, worktree, scratch, report="", outputs=()) -> str:
    """'' when PATH may be written: inside the worktree or the scratch dir, or exactly the REPORT file (the one report path the brief names, '' for none), or a listed output (vibe_outputs; a relative spelling of one is refused with its absolute path); else the deny text. A `~` or `$` left after expansion is denied: the guard cannot resolve it."""
    expanded = os.path.expandvars(os.path.expanduser(path))
    example = f"`{worktree}/file.md`, a literal path under the worktree."
    if expanded.startswith("~") or "$" in expanded:
        return _retryable(
            f"write {path} has a `~` or `$` the guard cannot resolve; the target is denied. Write to a literal path inside the worktree.", example
        )
    real = os.path.join(worktree, expanded) if not os.path.isabs(expanded) else expanded
    if _under(real, worktree) or _under(real, scratch):
        return _retryable(named, example) if (named := spelled_refusal(path, expanded, outputs)) else ""
    if (report and os.path.realpath(real) == os.path.realpath(report)) or output_allowed(expanded, real, outputs):
        return ""
    return _retryable(
        f"write {path} is outside the job worktree {worktree} and scratch {scratch}; the practices folder is read-only. Write inside the worktree.", example
    )


def _operand_inside(op, roots, cwd=None) -> bool:
    """True when the path operand OP, relative to CWD (the worktree when None), resolves (links resolved) inside one of ROOTS. A stdin `-`, or a `~`, `$` or brace (`{`) the guard cannot expand, is not provably inside:
    the shell expands it after the guard looks, so `*/..` can reach a link's target. A glob (`*?[`) is expanded here: it is inside when it matches at least one path and every match resolves inside one of ROOTS."""
    if op == "-" or "~" in op or "$" in op or "{" in op:
        return False
    base = roots[0] if cwd is None else cwd
    if GLOB_OR_BRACE_RE.search(op):
        # escape the base only: a root holding `[`, `*` or `?` must match itself, the operand stays a glob
        pattern = op if os.path.isabs(op) else os.path.join(glob.escape(base), op)
        matches = glob.glob(pattern)
        return bool(matches) and all(any(_under(match, root) for root in roots) for match in matches)
    path = op if os.path.isabs(op) else os.path.join(base, op)
    return any(_under(path, root) for root in roots)


def _grep_tree_inside(operands, recursive, roots, cwd) -> bool:
    """True when a recursive grep run in CWD reads only inside one of ROOTS (the worktree and the read-only pipeline home): it names path operands, all inside, and follows no link (`-R` and `--dereference-recursive` do)."""
    if not operands:
        return False
    if any(w == "--dereference-recursive" or (not w.startswith("--") and "R" in w) for w in recursive):
        return False
    return all(_operand_inside(op, roots, cwd) for op in operands)


def _ls_recursive(argv) -> bool:
    """True when the ls call ARGV has a recursive option (`-R`, `--recursive`) before any `--`."""
    for a in argv[1:]:
        if a == "--":
            return False
        if LS_RECURSIVE_RE.match(a):
            return True
    return False


def _ls_paths(argv, quoted=frozenset()) -> list:
    """-> the path words of the ls call ARGV: every non-option word, the words after `--` all of them; ['.'] when none. An option value counts as a path too: that only refuses more, never less. QUOTED are the words the raw segment quoted."""
    words = _without_redirect_words(argv, quoted)[1:]
    if "--" in words:
        k = words.index("--")
        return [w for w in words[:k] if not w.startswith("-")] + words[k + 1 :] or ["."]
    return [w for w in words if not w.startswith("-")] or ["."]


def _find_paths(argv, quoted=frozenset()):
    """-> the path operands of the find call ARGV: the words before its first expression word, or ['.'] when there are none. None when a global option (-H, -L, -P, -O, -D) comes first: the paths would then follow it, not be shown in front. QUOTED are the words the raw segment quoted."""
    words = _without_redirect_words(argv, quoted)[1:]
    k = next((i for i, w in enumerate(words) if w.startswith(FIND_EXPRESSION_START)), len(words))
    if k == 0 and words and words[0].startswith(FIND_GLOBAL_PREFIXES):
        return None
    return words[:k] or ["."]


def _follows_links(argv) -> bool:
    """True when the ls or find call ARGV follows symbolic links: `-L` (also in a bundle such as `-lRL`), `--dereference*` or the GNU find `-follow`."""
    return any(w.startswith("--dereference") or w in FIND_LINK_OPTIONS or (w.startswith("-") and not w.startswith("--") and "L" in w) for w in argv[1:])


def _find_action(argv) -> str:
    """-> the first find action word of ARGV that runs a command or writes a file (FIND_ACTIONS), '' when none."""
    return next((w for w in argv[1:] if w in FIND_ACTIONS), "")


def _tree_read_inside(name, argv, roots, cwd, quoted=frozenset()) -> bool:
    """True when the ls -R or find call ARGV walks only paths inside one of ROOTS, relative to CWD (False when CWD is unknown), and follows no link. QUOTED are the words the raw segment quoted."""
    if cwd is None or _follows_links(argv):
        return False
    paths = _ls_paths(argv, quoted) if name == "ls" else _find_paths(argv, quoted)
    return paths is not None and all(_operand_inside(p, roots, cwd) for p in paths)


def _find_action_deny(action, worktree) -> str:
    """-> the deny text for a find call with the ACTION predicate: it runs a command or writes a file, which the guard does not check."""
    return _retryable(
        f"`find` with `{action}` runs a command or writes a file, which the guard does not check, so it is refused. "
        "Find the files with `find DIR -name PATTERN` and no action, then read them with `grep` or `cat` on literal paths inside the worktree.",
        f"`find {worktree} -name '*.md'`, a find with no action inside the worktree.",
    )


def _recursive_reason(argv, worktree, cwd, read="", quoted=frozenset()) -> str:
    """'' when ARGV is no tree read, or a read that stays inside WORKTREE, the read-only PIPELINE_READ_DIRS or the project work dir READ (when named), relative to CWD (the directory the shell runs it in; None when the shell may be
    elsewhere), with no link followed: a `grep -r` (no `-R`), an `ls -R DIR` or a `find DIR` with no action (TREE_READERS). Else the deny text, naming the refused segment: an outside `grep -r`, `grep -R`, an `ls -R` or `find` outside
    the worktree, a `find` action. Vibe always asks for an approval for a recursive reader (it "can open sensitive files it never names"), and a headless run cannot give one, so the call would only be refused with no hint. Telling the model the way out saves its turns."""
    if not argv:
        return ""
    name = os.path.basename(argv[0])
    roots = (worktree, *PIPELINE_READ_DIRS, *([read] if read else []))
    if name in RECURSIVE_GREPS:
        operands, recursive = _grep_parts(argv)
        if not recursive or (cwd is not None and _grep_tree_inside(operands, recursive, roots, cwd)):
            return ""
    elif name not in TREE_READERS or (name == "ls" and not _ls_recursive(argv)):
        return ""
    elif name == "find" and (action := _find_action(argv)):
        return _find_action_deny(action, worktree)
    elif _tree_read_inside(name, argv, roots, cwd, quoted):
        return ""
    return _recursive_deny(name, worktree, shlex.join(argv), argv)


def _cd_dir(seg, cur, worktree):
    """-> the real directory that the `cd TARGET` segment SEG moves the shell to, from CUR, when TARGET is one plain word naming an existing directory under WORKTREE; else None."""
    m = CD_SEGMENT_RE.match(seg.strip())
    if cur is None or not m:
        return None
    try:
        (target,) = shlex.split(m.group("target"))
    except ValueError:
        return None
    if "~" in target or "$" in target or GLOB_OR_BRACE_RE.search(target):
        return None
    path = os.path.realpath(os.path.join(cur, target))
    return path if os.path.isdir(path) and _under(path, worktree) else None


def _segment_cwds(cmd, segs, worktree) -> list:
    """-> for each of SEGS the directory the shell runs it in: WORKTREE, or the directory inside it that a leading `cd` before it moved the shell to. None when the shell may run
    it elsewhere: a cd, pushd or popd that is not a plain `cd DIR` under WORKTREE, a cd in a command with a subshell, group or background job, a cd beside a pipe or `||`
    (the cd may not persist to the next command), or a segment after a pipe or `||`. A `cd DIR && grep ... | head` keeps the directory for the grep before the pipe."""
    if SHELL_DIR_RE.search(cmd) is not None and BELOW_SHELL_RE.search(unquoted_text(cmd)):
        return [None] * len(segs)
    parts = split_with_separators(cmd)
    cwds, cur = [], worktree
    for k in range(0, len(parts), 2):
        seg = parts[k].strip()
        if not seg:
            continue
        is_cd = SHELL_DIR_RE.search(seg) is not None
        left = parts[k - 1] if k else ""
        right = parts[k + 1] if k + 1 < len(parts) else ""
        in_pipe = left in PIPE_OPS or (is_cd and right in PIPE_OPS)
        cwds.append(None if in_pipe else cur)
        if is_cd and in_pipe:
            cur = None  # a cd beside a pipe or `||` may not run or persist: the shell dir is unknown after it
        elif is_cd:
            cur = _cd_dir(seg, cur, worktree)
    return cwds


def _stage_dir(report) -> str:
    """-> the stage work dir that the REPORT file sits in (`<stage>/reports/report-aN.md` gives `<stage>`). A cd there is allowed when a report is named and the rest of the command only reads (_reads_only): each write is still checked on its own, so only the report file is writable."""
    return os.path.dirname(os.path.dirname(report))


def _cd_target(argv):
    """-> the one target word of `cd ARGV` (redirects dropped), or None when there is no single target or the guard cannot resolve it (`-`, `~`, `$`, a glob or a brace list)."""
    targets = [w for w in argv[1:] if not REDIRECT_WORD_RE.match(w)]
    target = targets[0] if len(targets) == 1 else None
    if target is None or target == "-" or "~" in target or "$" in target or GLOB_OR_BRACE_RE.search(target):
        return None
    return target


def _cd_reason(argv, cwd, worktree, report="") -> str:
    """'' when ARGV is no cd, pushd or popd, or one that moves the shell to a plain path inside WORKTREE (relative to CWD, None when the shell may be elsewhere: then only an
    absolute path counts), or into the stage work dir of REPORT (when named). Else the deny text: a directory outside the worktree (`..`, `/etc`, a link out) or one the guard cannot resolve (`~`, `$`, a glob, `-`, no target)."""
    if not argv:
        return ""
    name = argv[0].lstrip("({")
    if name not in CD_NAMES:
        return ""
    if name != "cd":
        return _retryable(
            f"`{name}` moves the shell in a way the guard does not follow. Move with `cd DIR` to a plain path under the worktree {worktree}.", CD_EXAMPLE
        )
    target = _cd_target(argv)
    if target is None:
        return _retryable(
            f"`cd` target cannot be resolved by the guard, so the shell may leave the job worktree {worktree}. Move with `cd DIR` to a plain path under the worktree.",
            CD_EXAMPLE,
        )
    if cwd is None and not os.path.isabs(target):
        return _retryable(
            f"`cd {target}` runs after a pipe, group or `||`, where the guard cannot tell the directory. Use an absolute path under the worktree {worktree}.",
            CD_EXAMPLE,
        )
    path = target if os.path.isabs(target) or cwd is None else os.path.join(cwd, target)
    if _under(path, worktree) or (report and _under(path, _stage_dir(report))):
        return ""
    return _retryable(
        f"`cd {target}` leaves the job worktree {worktree}. Work inside the worktree; name files there with relative paths.",
        f"`ls {worktree}`, the worktree as an absolute path, with no cd.",
    )


def _again_reason(why) -> str:
    """-> the one-line deny for a call refused again with the same WHY: the text before RETRY_MARK (the refusal and the allowed form, the example is not repeated). A deny text without the mark is returned whole: a path in it may hold '. '."""
    short, found, _ = why.partition(RETRY_MARK)
    return short.rstrip() if found else why


def _brace_read_reason(cmd) -> str:
    """'' when CMD has no brace list in a recursive `grep` or `ls`; else the deny text. The segment split cuts a brace list at its commas, so `grep -rh x docs/{../..,x}` passes with only `docs/` checked; the raw command is checked here."""
    match = RECURSIVE_READ_CMD_RE.search(cmd)
    if match and BRACE_LIST_RE.search(cmd):
        return _recursive_deny(match.group(1))
    return ""


def _redirect_reason(cmd, worktree, scratch, report="") -> str:
    """'' when every shell redirect in CMD writes inside the worktree or scratch, to the REPORT file (when named) or to /dev/null; else the deny text of the first one that does not."""
    for m in REDIRECT_RE.finditer(_plain_redirects(cmd)):
        target = _redirect_path(m.group(1))
        if target == DEV_NULL:
            continue
        if "$" in target or "`" in target:
            return _retryable(
                f"shell redirect target `{target}` holds a shell variable or command substitution, which the guard does not resolve, so the write is refused. "
                f"Write the full literal path with no variable. For a loop over several targets, write a script file in the scratch dir {scratch} with the full paths and run that file.",
                f"`printf x > {worktree}/file.md`, the full path with no variable.",
            )
        if _write_reason(target, worktree, scratch, report):
            return _retryable(
                f"shell redirect to {target} is outside the job worktree {worktree} and scratch {scratch}. Redirect inside the worktree.",
                f"`printf x > {worktree}/file.md`, a path inside the worktree.",
            )
    return ""


def _bash_reason(cmd, worktree, scratch, read="", report="") -> str:
    """'' when the shell command is allowed; else the deny text of the first rule it breaks. A shell `-c` string is checked as a command of its own. Shell redirects are checked here; every other shell write (cp, tee, rm, sed -i, ...) is bounded by outside_workdir in the job config, and a file an interpreter writes is not checked (LIMIT in the config comment)."""
    segs = segments_of(cmd)
    why = env_config_reason(cmd, is_git_call(cmd)) or _brace_read_reason(cmd)
    if why:
        return why
    stage_report = report if _reads_only(cmd, segs) else ""  # a cd into the stage dir only when nothing else in CMD can write there
    for seg, cwd in zip(segs, _segment_cwds(cmd, segs, worktree), strict=True):
        argv = argv_of(seg)
        body = shell_c_body(argv)
        if body is not None:
            why = _bash_reason(body, worktree, scratch, read, report)
            if why:
                return why
        why = _cd_reason(argv, cwd, worktree, stage_report) or git_reason(argv) or _recursive_reason(argv, worktree, cwd, read, quoted_words(seg))
        if why:
            return why
        why = _relative_redirect_reason(seg, cwd, worktree) or _relative_write_reason(argv, cwd, worktree)
        if why:
            return why
        why = _runner_reason(argv)
        if why:
            return why
    return _redirect_reason(cmd, worktree, scratch, report)


def check(data, worktree, scratch, report="", read="", outputs=()) -> str:
    """-> '' to allow the Vibe pre_tool call DATA ({tool_name, tool_input}, the payload of Vibe's hooks), or the deny reason. REPORT: the one report path the brief names (or '').
    READ: the project work dir a recursive read may reach (or ''); it is a read root only, no write is allowed there. OUTPUTS: the listed Outputs files (vibe_outputs)."""
    tool = data.get("tool_name")
    args = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    if tool in WRITE_TOOLS:
        p = next((args[k] for k in PATH_KEYS if isinstance(args.get(k), str) and args.get(k)), "")
        if not p:
            return _retryable(
                f"{tool} call has no usable path key ({'/'.join(PATH_KEYS)}); the call is denied. Pass the target path.",
                f"`{tool}` with `{PATH_KEYS[0]}` set to `{worktree}/file.md`.",
            )
        return _write_reason(p, worktree, scratch, report, outputs)
    if tool in BASH_TOOLS:
        cmd = args.get("command")
        if not isinstance(cmd, str):
            return _retryable(
                "bash call has no usable command string; the call is denied. Pass the command as a string.",
                "`command` set to a string such as `ls DIR`.",
            )
        return _bash_reason(cmd, worktree, scratch, read, report)
    return ""


def _rewritten(data, worktree):
    """-> (True, DATA with the rewritten command) when a bash call has a recursive grep over plain files, else (False, DATA): the call then runs without the approval Vibe asks for a recursive reader."""
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    cmd = tool_input.get("command")
    if data.get("tool_name") not in BASH_TOOLS or not isinstance(cmd, str):
        return False, data
    new = rewrite_command(cmd, str(data.get("cwd") or worktree))
    if new is None:
        return False, data
    return True, {**data, "tool_input": {**tool_input, "command": new}}


def _json_in():
    data = json.load(sys.stdin)
    if not isinstance(data, dict):
        raise ValueError("hook input is not a JSON object")
    return data


def _report_arg(argv) -> str:
    """The absolute report path named by `report=<path>` in ARGV[4:], or '' when none is named."""
    named = [a[len(REPORT_ARG) :] for a in argv[4:] if a.startswith(REPORT_ARG)]
    return os.path.abspath(named[0]) if named and named[0] else ""


def _read_arg(argv) -> str:
    """The absolute project work dir named by `read=<dir>` in ARGV[4:], or '' when none is named."""
    named = [a[len(READ_ARG) :] for a in argv[4:] if a.startswith(READ_ARG)]
    return os.path.abspath(named[0]) if named and named[0] else ""


def _side_hook(mode, argv, state) -> None:
    """`notify` logs an approval request as blocked; `pre-llm` prints the stop deny once LIMIT calls were blocked. Both fail open."""
    try:
        if mode == "notify":
            _record_blocked(_json_in(), state)
            return
        why = stop_reason(state, int(argv[4]) if len(argv) > 4 else 0, argv[5] if len(argv) > 5 else "blocked")
        if why:
            print(json.dumps({"decision": "deny", "reason": why}))
    except (ValueError, OSError):
        pass


def hook_main(argv) -> int:
    """Hook entry: `hook_main([mode, worktree, scratch, state, ...])`. Modes: `start` prepares the scratch dir; `pre-tool` prints {decision, reason} on deny and logs the call
    in the state dir; `notify` logs an approval request as blocked; `pre-llm` ends the run (deny) once LIMIT calls were blocked. Per mode the rest of argv differs: `pre-llm` takes LIMIT as argv[4] and MARK as argv[5];
    `pre-tool` takes the report path only as the named argument `report=<path>` (REPORT_ARG, any position from argv[4]), the one write it allows outside the worktree and scratch. `pre-tool` fails closed on bad input; `notify` and `pre-llm` fail open."""
    if len(argv) < 3:
        print(json.dumps({"decision": "deny", "reason": "hook called without mode, worktree and scratch; the call is denied."}))
        return 0
    mode, worktree, scratch = argv[0], argv[1], argv[2]
    state = argv[3] if len(argv) > 3 else scratch
    if mode == "start":
        os.makedirs(scratch, exist_ok=True)
        return 0
    if mode in ("notify", "pre-llm"):
        _side_hook(mode, argv, state)
        return 0
    rewritten, data = False, {}
    try:
        data = _json_in()
        rewritten, data = _rewritten(data, os.path.abspath(worktree))
        why = check(data, os.path.abspath(worktree), os.path.abspath(scratch), _report_arg(argv), _read_arg(argv), outputs_arg(argv))
        _record_call(data, state)
    except (ValueError, OSError) as err:
        why = f"hook input cannot be checked ({err}); the call is denied."
    if why:
        again = _refused_before(state, why)
        _log_blocked(state, "refused by the guard", why)
        print(json.dumps({"decision": "deny", "reason": _again_reason(why) if again else why}))
    elif rewritten:
        print(json.dumps({"decision": "allow", "hook_specific_output": {"tool_input": data["tool_input"]}}))
    return 0
