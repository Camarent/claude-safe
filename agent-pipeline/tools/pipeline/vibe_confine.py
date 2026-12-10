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

from .configuration import PRACTICES_DIR, TOOLS_DIR, VIBE_LOG_TEXT_MAX, test_runners
from .vibe_confine_rules import (
    CD_JOINERS,
    CD_SEGMENT_RE,
    DEV_NULL,
    GREP_VALUE_LETTERS,
    GREP_VALUE_LONG,
    RECURSIVE_GREPS,
    RECURSIVE_OPT_RE,
    REDIRECT_WORD_RE,
    _all_files,
    _apply_edits,
    _cd_to_cwd,
    _grep_parts,
    _relative_forms,
    _relative_operand,
    _rewrite_segment,
    _same_words,
    _under,
    _without_recursion,
    rewrite_command,
)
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
]

WRITE_TOOLS = ("file_system.write_file", "file_system.edit")  # Vibe tools that write a file (the tool_input path key is PATH_KEYS)
BASH_TOOLS = (
    "file_system.bash",
    "process_start",
)  # the pre_tool `tool_name` of a shell command: Vibe sends the qualified name (its reference: hooks, wire protocol)
PATH_KEYS = ("path", "file_path")
CALLS_LOG = "vibe-calls.jsonl"  # the pre_tool calls of one session, one JSON line each (the state dir of the session)
BLOCKED_LOG = "vibe-blocked.jsonl"  # the calls that waited for an approval, one JSON line each
GLOB_OR_BRACE_RE = re.compile(r"[*?\[{]")  # a shell pattern or brace list the guard does not expand: its operand is not checked as a literal path
LS_RECURSIVE_RE = re.compile(r"^(--recursive|-[A-Za-z]*R[A-Za-z]*)$")
BRACE_LIST_RE = re.compile(r"\{[^{}\s]*(?:,|\.\.)[^{}\s]*\}")  # a brace list bash expands (`{a,b}`, `{a..b}`)
RECURSIVE_READ_CMD_RE = re.compile(r"(?:^|[\s;&|(])(grep|ls)\b[^;&|]*\s(?:-[A-Za-z]*[rR][A-Za-z]*|--recursive|--dereference-recursive)\b")
REDIRECT_RE = re.compile(
    r"(?:\d*>>?\|?|\d*>&|&>)\s*((?:\"[^\"]*\"|'[^']*'|[^\s;&|<>\"'])+)"
)  # `>|` noclobber, `>&file` and `&>` redirect forms too; a quoted target keeps its spaces and is unquoted by _redirect_path
QRUN_HEAD_RE = re.compile(r"^cs-qrun\b")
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


def _redirect_path(raw) -> str:
    """-> the file name a shell redirect RAW writes to, with its quoting removed (`"/etc/x"` -> `/etc/x`); RAW itself when it does not parse."""
    try:
        return "".join(shlex.split(raw))
    except ValueError:
        return raw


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


def _recursive_reason(argv, worktree, cwd, read="") -> str:
    """'' when ARGV is no recursive search, or a grep -r that reads only paths inside WORKTREE, the read-only PIPELINE_READ_DIRS or the project work dir READ (when named), relative to CWD (the directory the shell runs it in; None when the shell may be
    elsewhere), and no link followed. Else the deny text for a recursive
    search (`grep -r` outside the worktree, `grep -R`, `ls -R`): Vibe always asks for an approval for a recursive reader (it "can open sensitive files it never names"),
    and a headless run cannot give one, so the call would only be refused with no hint. Telling the model the way out saves its turns."""
    if not argv:
        return ""
    name = os.path.basename(argv[0])
    if name in RECURSIVE_GREPS:
        operands, recursive = _grep_parts(argv)
        roots = (worktree, *PIPELINE_READ_DIRS, *([read] if read else []))
        if not recursive or (cwd is not None and _grep_tree_inside(operands, recursive, roots, cwd)):
            return ""
    elif name == "ls":
        opts = []
        for a in argv[1:]:
            if a == "--":
                break
            opts.append(a)
        if not any(LS_RECURSIVE_RE.match(a) for a in opts):
            return ""
    else:
        return ""
    return _recursive_deny(name)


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
        if left in PIPE_OPS or (is_cd and right in PIPE_OPS):
            cur = None
        cwds.append(cur)
        if is_cd:
            cur = _cd_dir(seg, cur, worktree)
    return cwds


def _cd_reason(argv, cwd, worktree) -> str:
    """'' when ARGV is no cd, pushd or popd, or one that moves the shell to a plain path inside WORKTREE (relative to CWD, None when the shell may be elsewhere: then only an
    absolute path counts). Else the deny text: a directory outside the worktree (`..`, `/etc`, a link out) or one the guard cannot resolve (`~`, `$`, a glob, `-`, no target)."""
    if not argv:
        return ""
    name = argv[0].lstrip("({")
    if name not in CD_NAMES:
        return ""
    if name != "cd":
        return _retryable(
            f"`{name}` moves the shell in a way the guard does not follow. Move with `cd DIR` to a plain path under the worktree {worktree}.", CD_EXAMPLE
        )
    targets = [w for w in argv[1:] if not REDIRECT_WORD_RE.match(w)]
    target = targets[0] if len(targets) == 1 else None
    if target is None or target == "-" or "~" in target or "$" in target or GLOB_OR_BRACE_RE.search(target):
        return _retryable(
            f"`cd` target cannot be resolved by the guard, so the shell may leave the job worktree {worktree}. Move with `cd DIR` to a plain path under the worktree.",
            CD_EXAMPLE,
        )
    if os.path.isabs(target):
        path = target
    elif cwd is None:
        return _retryable(
            f"`cd {target}` runs after a pipe, group or `||`, where the guard cannot tell the directory. Use an absolute path under the worktree {worktree}.",
            CD_EXAMPLE,
        )
    else:
        path = os.path.join(cwd, target)
    if _under(path, worktree):
        return ""
    return _retryable(f"`cd {target}` leaves the job worktree {worktree}. Work inside the worktree; name files there with relative paths.", CD_EXAMPLE)


RECURSIVE_ALLOWED_FORM = "name the files with Vibe's grep tool or bash, or a glob such as `DIR/*.md`, inside the worktree, the pipeline read dirs or the project work dir; no -r elsewhere"


RETRY_MARK = "Do not retry it in another form. "
CD_EXAMPLE = "`cd DIR && ls`, with DIR a plain path under the worktree."


def _retryable(refusal, example) -> str:
    """-> REFUSAL (the refusal and the allowed form), then RETRY_MARK, then EXAMPLE. Every repeatable deny text is built here, so _again_reason keeps only the text before the mark on a repeat."""
    return f"{refusal} {RETRY_MARK}Example: {example}"


def _recursive_deny(name) -> str:
    """-> the deny text for a recursive search by the command NAME (`grep`, `ls`): the approval a headless run cannot give, and the way out. The text before RETRY_MARK is the one-line form."""
    return _retryable(
        f"`{name}` with a recursive option needs an approval that this run cannot give, so it is refused. Allowed: {RECURSIVE_ALLOWED_FORM}.",
        "`ls DIR`, then `grep PATTERN DIR/one.md DIR/two.md`.",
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


def _redirect_reason(cmd, worktree, scratch) -> str:
    """'' when every shell redirect in CMD writes inside the worktree or scratch (or to /dev/null); else the deny text of the first one that does not."""
    for m in REDIRECT_RE.finditer(cmd):
        target = _redirect_path(m.group(1))
        if target == DEV_NULL:
            continue
        if _write_reason(target, worktree, scratch):
            return _retryable(
                f"shell redirect to {target} is outside the job worktree {worktree} and scratch {scratch}. Redirect inside the worktree.",
                f"`printf x > {worktree}/file.md`, a path inside the worktree.",
            )
    return ""


def _bash_reason(cmd, worktree, scratch, read="") -> str:
    """'' when the shell command is allowed; else the deny text of the first rule it breaks. A shell `-c` string is checked as a command of its own. Shell redirects are checked here; every other shell write (cp, tee, rm, sed -i, ...) is bounded by outside_workdir in the job config, and a file an interpreter writes is not checked (LIMIT in the config comment)."""
    segs = segments_of(cmd)
    why = env_config_reason(cmd, is_git_call(cmd)) or _brace_read_reason(cmd)
    if why:
        return why
    for seg, cwd in zip(segs, _segment_cwds(cmd, segs, worktree), strict=True):
        argv = argv_of(seg)
        body = shell_c_body(argv)
        if body is not None:
            why = _bash_reason(body, worktree, scratch, read)
            if why:
                return why
        why = _cd_reason(argv, cwd, worktree) or git_reason(argv) or _recursive_reason(argv, worktree, cwd, read)
        if why:
            return why
        head = shlex.join(argv)
        if argv and not QRUN_HEAD_RE.match(head) and any(re.match(r, head) for r in test_runners()):
            return _retryable(
                f"test run `{head}` is not wrapped in cs-qrun. Run it as `cs-qrun -- {head}`.", f"`cs-qrun -- {head}`, the same command after `cs-qrun --`."
            )
    return _redirect_reason(cmd, worktree, scratch)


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
        return _bash_reason(cmd, worktree, scratch, read)
    return ""


def _append(path, record) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def _rows(path) -> list[dict]:
    """-> the JSON lines of the log at PATH (none when it does not exist or a line is not JSON)."""
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except OSError:
        return []
    return rows


def _record_call(data, state) -> None:
    """Log the pre_tool call: the approval notice that follows names only the tool, so the command is read from here."""
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    cmd = tool_input.get("command") or tool_input.get("path") or tool_input.get("file_path") or ""
    _append(os.path.join(state, CALLS_LOG), {"tool": data.get("tool_name"), "command": str(cmd)[:VIBE_LOG_TEXT_MAX]})


def _record_blocked(data, state) -> None:
    """An `approval_requested` notice: a headless run cannot answer it, so the call is refused. Log it with the command of the last pre_tool call."""
    if data.get("notification_type") != "approval_requested":
        return
    calls = _rows(os.path.join(state, CALLS_LOG))
    last = calls[-1] if calls else {}
    _append(
        os.path.join(state, BLOCKED_LOG),
        {
            "tool": data.get("tool_name") or last.get("tool"),
            "command": last.get("command", ""),
            "why": str(data.get("message") or data.get("reason") or "needs an approval")[:VIBE_LOG_TEXT_MAX],
        },
    )


def _log_blocked(state, tool, why) -> None:
    """Count a call the guard refused: the model sees the reason, and too many refusals stop the run (stop_reason)."""
    try:
        calls = _rows(os.path.join(state, CALLS_LOG))
        last = calls[-1] if calls else {}
        _append(os.path.join(state, BLOCKED_LOG), {"tool": last.get("tool") or tool, "command": last.get("command", ""), "why": str(why)[:VIBE_LOG_TEXT_MAX]})
    except OSError:
        pass


def _refused_before(state, why) -> bool:
    """True when the state dir STATE's log already holds a refusal with the same WHY (compared as logged, up to VIBE_LOG_TEXT_MAX)."""
    text = str(why)[:VIBE_LOG_TEXT_MAX]
    return any(row.get("why") == text for row in _rows(os.path.join(state, BLOCKED_LOG)))


def refused_calls(state) -> list[dict]:
    """-> every refused call logged in the state dir STATE as {tool, command, why}, in full (the log keeps each text up to VIBE_LOG_TEXT_MAX); [] when none."""
    return [
        {"tool": str(row.get("tool") or ""), "command": str(row.get("command") or ""), "why": str(row.get("why") or "")}
        for row in _rows(os.path.join(state, BLOCKED_LOG))
    ]


def stop_reason(state, limit, mark) -> str:
    """-> the answer that ends the run when LIMIT or more calls waited for an approval (LIMIT 0: never), else ''. It starts with MARK."""
    blocked = _rows(os.path.join(state, BLOCKED_LOG))
    if not limit or len(blocked) < limit:
        return ""
    seen = "; ".join(f"{b.get('command') or b.get('tool')} [{b.get('why') or 'refused'}]" for b in blocked[:limit])
    return (
        f"{mark}: {len(blocked)} tool calls were refused and not run (the guard denied them, or they needed an approval that a headless run cannot give): {seen}. "
        "Stopped instead of trying more forms of the same call."
    )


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
