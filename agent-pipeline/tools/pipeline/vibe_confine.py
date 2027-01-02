"""vibe_confine: the bash and file-write rules of a Mistral Vibe job session.

- check(data, worktree, scratch): the pre_tool verdict, '' to allow or the deny reason. hook_main runs it as the hook process.
- _bash_reason and _write_reason: the rules check applies; the git rules and argv_of live in vibe_git;
  the shell-word split (segments_of, substitution_bodies) lives in shellwords.
"""

import glob
import json
import os
import re
import shlex
import sys
from dataclasses import replace

from . import report_guard, vibe_side_hooks
from .command_wrap import limit_why, source_text, started
from .configuration import (
    AGENT_TOOL_TIMEOUT_S,
    HOOK_MIN_ARGS,
    HOOK_STATE_ARG,
    PRACTICES_DIR,
    TOOLS_DIR,
    report_input_path,
)
from .configuration.vibe_guard import SANDBOX_ARG
from .gate_record import QRUN_NAMES
from .qrun_chain import is_qrun
from .shellwords import segments_of, substitution_bodies
from .vibe_behaviour import behaviour_reason, command_words_reason, python_text_reason
from .vibe_brace import (
    BRACE_LIST_RE,
    GLOB_CHARS_RE,
    RECURSIVE_READ_CMD_RE,
    backtick_deny,
    backtick_read,
    find_brace_list,
    find_hidden_deny,
    find_hidden_word,
    shell_commands,
)
from .vibe_cd import (
    GLOB_OR_BRACE_RE,
    cd_reason,
    segment_cwds,
    xargs_argv,
)
from .vibe_confine_rules import (
    DEV_NULL,
    FIND_ACTIONS,
    FIND_EXPRESSION_START,
    FIND_GLOBAL_PREFIXES,
    FIND_LINK_OPTIONS,
    RECURSIVE_GREPS,
    REDIRECT_RE,
    TREE_READERS,
    GuardContext,
    grep_parts,
    plain_redirects,
    quoted_words,
    reads_only,
    redirect_path,
    relative_redirect_reason,
    relative_write_reason,
    rewrite_command,
    runner_reason,
    under,
    unquoted_words,
    without_redirect_words,
)
from .vibe_deny import RETRY_MARK, recursive_deny, retryable
from .vibe_git import (
    argv_of,
    env_config_reason,
    git_reason,
    is_git_call,
    shell_c_body,
)
from .vibe_log import (
    log_blocked,
    record_call,
    refused_before,
)
from .vibe_outputs import output_allowed, outputs_arg, spelled_refusal

WRITE_TOOLS = ("file_system.write_file", "file_system.edit")  # Vibe tools that write a file (the tool_input path key is PATH_KEYS)
BASH_TOOLS = (
    "file_system.bash",
    "process_start",
)  # the pre_tool `tool_name` of a shell command: Vibe sends the qualified name (its reference: hooks, wire protocol)
PATH_KEYS = ("path", "file_path")
LS_RECURSIVE_RE = re.compile(r"^(--recursive|-[A-Za-z]*R[A-Za-z]*)$")
AGENT_ARG = "agent="  # the pre-tool hook's named argument carrying the agent of the session
REPORT_ARG = "report="  # the pre-tool hook's named argument carrying the report path: `report=<path>` (not a positional slot)
READ_ARG = "read="  # the pre-tool hook's named argument carrying the project work dir: `read=<dir>`, a read root for recursive reads only (writes stay denied)
PIPELINE_READ_DIRS = (
    PRACTICES_DIR,
    TOOLS_DIR,
)  # the pipeline home a read-only session may read: the guidelines and the tools (vibe --add-dir); writes there stay denied


def _write_reason(path, worktree, scratch, report="", outputs=()) -> str:
    """'' when PATH may be written: inside the worktree or the scratch dir, or exactly the REPORT file
    (the one report path the brief names, '' for none) or its input file, or a listed output (vibe_outputs; a relative spelling of one
    is refused with its absolute path); else the deny text. A `~` or `$` left after expansion is denied:
    the guard cannot resolve it."""
    expanded = os.path.expandvars(os.path.expanduser(path))
    example = f"`{worktree}/file.md`, a literal path under the worktree."
    if expanded.startswith("~") or "$" in expanded:
        return retryable(f"write {path} has a `~` or `$` the guard cannot resolve; the target is denied. Write to a literal path inside the worktree.", example)
    real = os.path.join(worktree, expanded) if not os.path.isabs(expanded) else expanded
    if under(real, worktree) or under(real, scratch):
        return retryable(named, example) if (named := spelled_refusal(path, expanded, outputs)) else ""
    if (report and os.path.realpath(real) in map(os.path.realpath, (report, report_input_path(report)))) or output_allowed(expanded, real, outputs):
        return ""
    return retryable(
        f"write {path} is outside the job worktree {worktree} and scratch {scratch}; the practices folder is read-only. Write inside the worktree.", example
    )


def _operand_inside(op, roots, cwd=None) -> bool:
    """True when the path operand OP, relative to CWD (the worktree when None), resolves (links resolved) inside one of ROOTS.
    A stdin `-`, or a `~`, `$` or brace (`{`) the guard cannot expand, is not provably inside:
    the shell expands it after the guard looks, so `*/..` can reach a link's target.
    A glob (`*?[`) is expanded here: it is inside when it matches at least one path
    and every match resolves inside one of ROOTS."""
    if op == "-" or "~" in op or "$" in op or "{" in op:
        return False
    base = roots[0] if cwd is None else cwd
    if GLOB_OR_BRACE_RE.search(op):
        # escape the base only: a root holding `[`, `*` or `?` must match itself, the operand stays a glob
        pattern = op if os.path.isabs(op) else os.path.join(glob.escape(base), op)
        matches = glob.glob(pattern)
        return bool(matches) and all(any(under(match, root) for root in roots) for match in matches)
    path = op if os.path.isabs(op) else os.path.join(base, op)
    return any(under(path, root) for root in roots)


def _grep_tree_inside(operands, recursive, roots, cwd) -> bool:
    """True when a recursive grep run in CWD reads only inside one of ROOTS (the worktree and the read-only pipeline home):
    it names path operands, all inside, and follows no link (`-R` and `--dereference-recursive` do)."""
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
    """-> the path words of the ls call ARGV: every non-option word, the words after `--` all of them; ['.'] when none.
    An option value counts as a path too: that only refuses more, never less. QUOTED are the words the raw segment quoted."""
    words = without_redirect_words(argv, quoted)[1:]
    if "--" in words:
        k = words.index("--")
        return [w for w in words[:k] if not w.startswith("-")] + words[k + 1 :] or ["."]
    return [w for w in words if not w.startswith("-")] or ["."]


def _find_paths(argv, quoted=frozenset()):
    """-> the path operands of the find call ARGV: the words before its first expression word, or ['.'] when there are none.
    None when a global option (-H, -L, -P, -O, -D) comes first: the paths would then follow it, not be shown in front.
    QUOTED are the words the raw segment quoted."""
    words = without_redirect_words(argv, quoted)[1:]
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
    """True when the ls -R or find call ARGV walks only paths inside one of ROOTS, relative to CWD (False when CWD is unknown),
    and follows no link. QUOTED are the words the raw segment quoted."""
    if cwd is None or _follows_links(argv):
        return False
    paths = _ls_paths(argv, quoted) if name == "ls" else _find_paths(argv, quoted)
    return paths is not None and all(_operand_inside(p, roots, cwd) for p in paths)


def _find_action_deny(action, worktree) -> str:
    """-> the deny text for a find call with the ACTION predicate: it runs a command or writes a file, which the guard does not check."""
    return retryable(
        f"`find` with `{action}` runs a command or writes a file, which the guard does not check, so it is refused. "
        "Find the files with `find DIR -name PATTERN` and no action, then read them with `grep` or `cat` on literal paths inside the worktree.",
        f"`find {worktree} -name '*.md'`, a find with no action inside the worktree.",
    )


def _find_deny(argv, worktree, unquoted) -> str:
    """-> the deny text for a `find` with a hidden word or an action, else ''."""
    if hidden := find_hidden_word(argv, unquoted):
        return find_hidden_deny(hidden, worktree)
    if action := _find_action(argv):
        return _find_action_deny(action, worktree)
    return ""


def _recursive_reason(argv, worktree, cwd, read="", quoted=frozenset(), unquoted=None) -> str:
    """'' when ARGV is no tree read, or a read that stays inside WORKTREE, the read-only PIPELINE_READ_DIRS
    or the project work dir READ (when named), relative to CWD (the directory the shell runs it in;
    None when the shell may be elsewhere), with no link followed: a `grep -r` (no `-R`), an `ls -R DIR`
    or a `find DIR` with no action (TREE_READERS). Else the deny text, naming the refused segment: an outside
    `grep -r`, `grep -R`, an `ls -R` or `find` outside the worktree, a `find` action.
    Vibe always asks for an approval for a recursive reader (it "can open sensitive files it never names"),
    and a headless run cannot give one, so the call would only be refused with no hint.
    Telling the model the way out saves its turns."""
    if not argv:
        return ""
    name = os.path.basename(argv[0])
    roots = (worktree, *PIPELINE_READ_DIRS, *([read] if read else []))
    if name in RECURSIVE_GREPS:
        operands, recursive = grep_parts(argv)
        if not recursive or (cwd is not None and _grep_tree_inside(operands, recursive, roots, cwd)):
            return ""
    elif name not in TREE_READERS or (name == "ls" and not _ls_recursive(argv)):
        return ""
    elif name == "find" and (deny := _find_deny(argv, worktree, unquoted)):
        return deny
    elif _tree_read_inside(name, argv, roots, cwd, quoted):
        return ""
    return recursive_deny(name, worktree, shlex.join(argv), argv)


def _again_reason(why) -> str:
    """-> the one-line deny for a call refused again with the same WHY: the text before RETRY_MARK
    (the refusal and the allowed form, the example is not repeated).
    A deny text without the mark is returned whole: a path in it may hold '. '."""
    short, found, _ = why.partition(RETRY_MARK)
    return short.rstrip() if found else why


def _brace_read_reason(cmd, worktree="") -> str:
    """'' when CMD has no brace list and no backtick substitution in a recursive `grep` or `ls`, or in a `find` call;
    else the deny text. The segment split cuts a brace list at its commas and braces,
    so `grep -rh x docs/{../..,x}` passes with only `docs/` checked, and `find . -name x {-delete,-print}`
    leaves no find segment with the list; the raw command is checked here."""
    match = RECURSIVE_READ_CMD_RE.search(cmd)
    if match and BRACE_LIST_RE.search(cmd):
        return recursive_deny(match.group(1))
    if name := backtick_read(cmd):
        return backtick_deny(name, worktree)
    brace = find_brace_list(cmd)
    return find_hidden_deny(brace, worktree) if brace else ""


def _xargs_brace_reason(cmd, worktree) -> str:
    """'' unless an unquoted brace (`xargs -I{} find . {}`) sits in a command that runs a recursive reader through xargs:
    the segment split cuts that command at the brace, so no segment holds both words."""
    for text, mask in shell_commands(cmd):
        if "{" in mask and (why := _recursive_reason(xargs_argv(text), worktree, None, unquoted=unquoted_words(text, GLOB_CHARS_RE))):
            return why
    return ""


def _redirect_reason(cmd, worktree, scratch, report="") -> str:
    """'' when every shell redirect in CMD writes inside the worktree or scratch, to the REPORT file (when named)
    or to /dev/null; else the deny text of the first one that does not."""
    for m in REDIRECT_RE.finditer(plain_redirects(cmd)):
        target = redirect_path(m.group(1))
        if target == DEV_NULL:
            continue
        if "$" in target or "`" in target:
            return retryable(
                f"shell redirect target `{target}` holds a shell variable or command substitution, which the guard does not resolve, so the write is refused. "
                f"Write the full literal path with no variable. "
                f"For a loop over several targets, write a script file in the scratch dir {scratch} with the full paths and run that file.",
                f"`printf x > {worktree}/file.md`, the full path with no variable.",
            )
        if _write_reason(target, worktree, scratch, report):
            return retryable(
                f"shell redirect to {target} is outside the job worktree {worktree} and scratch {scratch}. Redirect inside the worktree.",
                f"`printf x > {worktree}/file.md`, a path inside the worktree.",
            )
    return ""


def _bash_reason(cmd, worktree, scratch, read="", report="", wrapped=False) -> str:
    """'' when the shell command is allowed; else the deny text of the first rule it breaks.
    A shell `-c` string and the body of a `$(...)` or backtick substitution (inside double quotes too)
    are checked as commands of their own. Shell redirects are checked here; every other shell write
    (cp, tee, rm, sed -i, ...) is bounded by outside_workdir in the job config, and a file an interpreter writes
    is not checked (LIMIT in the config comment). WRAPPED: cs-qrun runs CMD, so the rules of behaviour_reason for WRAPPED hold."""
    segs = segments_of(cmd)
    why = "" if wrapped else command_words_reason(cmd)
    why = why or env_config_reason(cmd, is_git_call(cmd)) or _brace_read_reason(cmd, worktree) or _xargs_brace_reason(cmd, worktree)
    if why:
        return why
    only_reads = reads_only(cmd, segs)  # a cd into the stage dir or a read dir only when nothing else in CMD can write there
    stage_report = report if only_reads else ""
    read_dirs = (*PIPELINE_READ_DIRS, *([read] if read else [])) if only_reads else ()
    ctx = GuardContext(worktree, read_dirs, read, report, scratch, stage_report, wrapped)
    read_cwds = segment_cwds(cmd, segs, ctx, keep_pipe=True)  # the dir a read or cd is checked in
    write_cwds = segment_cwds(cmd, segs, ctx)  # the write rules keep the unknown dir after a pipe
    for seg, cwd, write_cwd in zip(segs, read_cwds, write_cwds, strict=True):
        why = _seg_bash_reason(seg, cwd, write_cwd, ctx)
        if why:
            return why
    for body in substitution_bodies(cmd):
        why = _bash_reason(body, worktree, scratch, read, report, wrapped)
        if why:
            return why
    return _redirect_reason(cmd, worktree, scratch, report)


def _seg_bash_reason(seg, cwd, write_cwd, ctx: GuardContext) -> str:
    """-> '' when segment SEG is allowed in the directory CWD (WRITE_CWD for the write rules),
    else the deny text of the first rule it breaks. A shell `-c` body, the commands of a python text and the command cs-qrun, snip or `uv run` starts are
    checked as commands of their own."""
    argv = xargs_argv(seg) or argv_of(seg)
    body = shell_c_body(argv)
    why = python_text_reason(argv) if body is None else _bash_reason(body, ctx.worktree, ctx.scratch, ctx.read, ctx.report, ctx.wrapped)
    if why:
        return why
    why = (
        cd_reason(argv, cwd, ctx.worktree, ctx.stage_report, ctx.read_dirs)
        or git_reason(argv)
        or _recursive_reason(argv, ctx.worktree, cwd, ctx.read, quoted_words(seg), unquoted_words(seg, GLOB_CHARS_RE))
    )
    if why:
        return why
    why = relative_redirect_reason(seg, write_cwd, ctx.worktree) or relative_write_reason(argv, write_cwd, ctx.worktree)
    if why or (why := "" if ctx.wrapped else runner_reason(argv)):
        return why
    inner = started(argv)
    if inner is None:
        return ""
    return _seg_bash_reason(source_text(seg, inner.words), cwd, write_cwd, replace(ctx, wrapped=ctx.wrapped or is_qrun(" ".join(argv))))


def _path_key_reason(tool, args, worktree) -> str:
    """-> '' when the write call names its file by one path key, else the deny text: with two, Vibe may write the one the guard did not judge."""
    named = [k for k in PATH_KEYS if k in args]
    if len(named) > 1:
        return retryable(
            f"{tool} call names more than one path key ({'/'.join(PATH_KEYS)}); the call is denied. Pass one path key.",
            f"`{tool}` with only `{PATH_KEYS[0]}` set.",
        )
    if not named or not isinstance(args[named[0]], str) or not args[named[0]]:
        return retryable(
            f"{tool} call has no usable path key ({'/'.join(PATH_KEYS)}); the call is denied. Pass the target path.",
            f"`{tool}` with `{PATH_KEYS[0]}` set to `{worktree}/file.md`.",
        )
    return ""


def _unreadable_reason(cmd) -> str:
    """-> the deny reason for a bash call whose command CMD is no text or is too big to judge (limit_why), '' for any other."""
    if not isinstance(cmd, str):
        return retryable(
            "bash call has no usable command string; the call is denied. Pass the command as a string.",
            "`command` set to a string such as `ls DIR`.",
        )
    why = limit_why(cmd)
    return retryable(why, "`ls DIR`, one plain command.") if why else ""


def check(data, worktree, scratch, report="", read="", outputs=(), agent="", sandboxed=False) -> str:
    """-> '' to allow the Vibe pre_tool call DATA ({tool_name, tool_input}, the payload of Vibe's hooks), or the deny reason.
    REPORT: the one report path the brief names (or '').
    READ: the project work dir a recursive read may reach (or ''); it is a read root only, no write is allowed there.
    OUTPUTS: the listed Outputs files (vibe_outputs). AGENT: the session's agent; one that writes only its report is held to that (report_guard).
    SANDBOXED: the session runs in agent_sandbox, whose mounts bound every path, so a bash call keeps only the behaviour rules."""
    tool = data.get("tool_name")
    args = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    if tool in WRITE_TOOLS:
        if why := _path_key_reason(tool, args, worktree):
            return why
        p = next(args[k] for k in PATH_KEYS if k in args)
        if report_guard.is_guarded(tool, agent):
            why = report_guard.deny_reason(p, worktree, report, agent)
            return retryable(why, "the input file of your report, as the brief names it.") if why else ""
        return _write_reason(p, worktree, scratch, report, outputs)
    if tool in BASH_TOOLS:
        cmd = args.get("command")
        if why := _unreadable_reason(cmd):
            return why
        return behaviour_reason(cmd) if sandboxed else _bash_reason(cmd, worktree, scratch, read, report)
    return ""


def _rewritten(data, worktree):
    """-> (True, DATA with the rewritten command) when a bash call has a recursive grep over plain files,
    else (False, DATA): the call then runs without the approval Vibe asks for a recursive reader."""
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    cmd = tool_input.get("command")
    if data.get("tool_name") not in BASH_TOOLS or not isinstance(cmd, str):
        return False, data
    new = rewrite_command(cmd, str(data.get("cwd") or worktree))
    if new is None:
        return False, data
    return True, {**data, "tool_input": {**tool_input, "command": new}}


def _with_run_time(data):
    """-> (True, DATA with the timeout of an agent's shell call) when a cs-qrun call gives a shorter one of its own, else (False, DATA):
    cs-qrun ends a run itself, and a kill before that loses its output."""
    args = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    given, cmd = args.get("timeout"), args.get("command")
    if data.get("tool_name") not in BASH_TOOLS or not isinstance(cmd, str) or not isinstance(given, int | float) or given >= AGENT_TOOL_TIMEOUT_S:
        return False, data
    if not any(name in cmd for name in QRUN_NAMES):
        return False, data
    return True, {**data, "tool_input": {**args, "timeout": AGENT_TOOL_TIMEOUT_S}}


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


def _agent_arg(argv) -> str:
    """The session's agent named by `agent=<name>` in ARGV[4:], or '' when none is named."""
    return next((a[len(AGENT_ARG) :] for a in argv[4:] if a.startswith(AGENT_ARG)), "")


def hook_main(argv) -> int:
    """Hook entry: `hook_main([mode, worktree, scratch, state, ...])`.
    Modes: `start` prepares the scratch dir; `pre-tool` prints {decision, reason} on deny and logs the call
    in the state dir; `notify` logs an approval request as blocked; `pre-llm` counts the turn and ends the run (deny)
    once LIMIT calls were blocked; `post-tool` adds the warning before the turn cap to the output of the call. Per mode the rest of argv differs:
    `pre-llm` takes LIMIT as argv[4] and MARK as argv[5]; `post-tool` takes the turn of the first warning as argv[4] and the cap as argv[5];
    `pre-tool` takes the report path only as the named argument `report=<path>` (REPORT_ARG, any position from argv[4]),
    the one write it allows outside the worktree and scratch. `pre-tool` fails closed on bad input;
    the other modes fail open."""
    if len(argv) < HOOK_MIN_ARGS:
        print(json.dumps({"decision": "deny", "reason": "hook called without mode, worktree and scratch; the call is denied."}))
        return 0
    mode, worktree, scratch = argv[0], argv[1], argv[2]
    state = argv[HOOK_STATE_ARG] if len(argv) > HOOK_STATE_ARG else scratch
    if mode == "start":
        os.makedirs(scratch, exist_ok=True)
        return 0
    if mode in vibe_side_hooks.MODES:
        vibe_side_hooks.run(mode, argv, state, _json_in)
        return 0
    rewritten, data = False, {}
    try:
        data = _json_in()
        rewritten, data = _rewritten(data, os.path.abspath(worktree))
        longer, data = _with_run_time(data)
        rewritten = rewritten or longer
        named = (_report_arg(argv), _read_arg(argv), outputs_arg(argv), _agent_arg(argv), SANDBOX_ARG in argv[4:])
        why = check(data, os.path.abspath(worktree), os.path.abspath(scratch), *named)
        record_call(data, state)
    except (ValueError, OSError, RecursionError) as err:
        why = f"hook input cannot be checked ({err}); the call is denied."
    if why:
        again = refused_before(state, why)
        log_blocked(state, "refused by the guard", why)
        print(json.dumps({"decision": "deny", "reason": _again_reason(why) if again else why}))
    elif rewritten:
        print(json.dumps({"decision": "allow", "hook_specific_output": {"tool_input": data["tool_input"]}}))
    return 0
