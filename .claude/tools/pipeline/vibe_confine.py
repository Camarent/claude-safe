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

from .configuration import PRACTICES_DIR, TOOLS_DIR, test_runners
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

WRITE_TOOLS = ("file_system.write_file", "file_system.edit")  # Vibe tools that write a file (the tool_input path key is PATH_KEYS)
BASH_TOOLS = (
    "file_system.bash",
    "process_start",
)  # the pre_tool `tool_name` of a shell command: Vibe sends the qualified name (its reference: hooks, wire protocol)
PATH_KEYS = ("path", "file_path")
CALLS_LOG = "vibe-calls.jsonl"  # the pre_tool calls of one session, one JSON line each (the state dir of the session)
BLOCKED_LOG = "vibe-blocked.jsonl"  # the calls that waited for an approval, one JSON line each
RECURSIVE_GREPS = ("grep", "egrep", "fgrep", "zgrep", "rgrep")
RECURSIVE_OPT_RE = re.compile(r"^(--(dereference-)?recursive|-[A-Za-z0-9]*[rR][A-Za-z0-9]*)$")  # -r, -R, -rn, -nR, -rA3, --recursive
REDIRECT_WORD_RE = re.compile(r"^(\d*>>?|&>>?|\d*<)(.*)$")  # a shell redirect word: `2>/dev/null` (target attached) or `>` (target is the next word)
GREP_VALUE_LETTERS = "efmABC"  # short grep options that take a value: the rest of the bundle, else the next word
GREP_VALUE_LONG = ("--regexp", "--file", "--max-count", "--after-context", "--before-context", "--context", "--include", "--exclude", "--exclude-dir")
GLOB_OR_BRACE_RE = re.compile(r"[*?\[{]")  # a shell pattern or brace list the guard does not expand: its operand is not checked as a literal path
LS_RECURSIVE_RE = re.compile(r"^(--recursive|-[A-Za-z]*R[A-Za-z]*)$")
COMMAND_LOG_MAX = 200  # characters of a command kept in the logs
REDIRECT_RE = re.compile(
    r"(?:\d*>>?\|?|\d*>&|&>)\s*((?:\"[^\"]*\"|'[^']*'|[^\s;&|<>\"'])+)"
)  # `>|` noclobber, `>&file` and `&>` redirect forms too; a quoted target keeps its spaces and is unquoted by _redirect_path
QRUN_HEAD_RE = re.compile(r"^cs-qrun\b")
DEV_NULL = "/dev/null"
CD_SEGMENT_RE = re.compile(rf"^cd\s+(?P<target>[^;&|<>]+?)(?:\s+2>{re.escape(DEV_NULL)})?$")  # `cd TARGET`, optional stderr redirect to DEV_NULL
CD_JOINERS = ("&&", ";")  # the chain operators after a leading cd that the cd can be dropped with
SHELL_DIR_RE = re.compile(
    r"(?:^|[\s;&|(){}])(?:cd|pushd|popd)(?=[\s;&|(){}]|$)"
)  # a word that moves the shell: a recursive grep after it may read outside the worktree
BELOW_SHELL_RE = re.compile(
    r"[|(){}`]|(?<![&<>])&(?![&>])"
)  # a pipe, group, subshell or background job, read from unquoted_text: a cd before it may not reach the next command (a `||` has a pipe too); `&&`, `>&` and `<&` are not background jobs
REPORT_ARG = "report="  # the pre-tool hook's named argument carrying the report path: `report=<path>` (not a positional slot)
PIPELINE_READ_DIRS = (
    PRACTICES_DIR,
    TOOLS_DIR,
)  # the pipeline home a read-only session may read: the guidelines and the tools (vibe --add-dir); writes there stay denied
CD_NAMES = ("cd", "pushd", "popd")  # the shell words that move the shell's directory


def _under(path, d) -> bool:
    """True when the real PATH is D or inside it (both resolved)."""
    p, base = os.path.realpath(path), os.path.realpath(d)
    return p == base or p.startswith(base.rstrip(os.sep) + os.sep)


def _write_reason(path, worktree, scratch, report="") -> str:
    """'' when PATH may be written: inside the worktree or the scratch dir, or exactly the REPORT file (the one report path the brief names, '' for none); else the deny text. A `~` or `$` left after expansion is denied: the guard cannot resolve it."""
    expanded = os.path.expandvars(os.path.expanduser(path))
    if expanded.startswith("~") or "$" in expanded:
        return f"write {path} has a `~` or `$` the guard cannot resolve; the target is denied. Write to a literal path inside the worktree."
    real = os.path.join(worktree, expanded) if not os.path.isabs(expanded) else expanded
    if _under(real, worktree) or _under(real, scratch):
        return ""
    if report and os.path.realpath(real) == os.path.realpath(report):
        return ""
    return f"write {path} is outside the job worktree {worktree} and scratch {scratch}; the practices folder is read-only. Write inside the worktree."


def _redirect_path(raw) -> str:
    """-> the file name a shell redirect RAW writes to, with its quoting removed (`"/etc/x"` -> `/etc/x`); RAW itself when it does not parse."""
    try:
        return "".join(shlex.split(raw))
    except ValueError:
        return raw


def _operand_inside(op, roots, cwd=None) -> bool:
    """True when the path operand OP, relative to CWD (the worktree when None), resolves (links resolved) inside one of ROOTS. A stdin `-`, or a `~`, `$`, glob (`*?[`) or brace (`{`) the guard cannot expand, is not provably inside:
    the shell expands it after the guard looks, so `*/..` can reach a link's target."""
    if op == "-" or "~" in op or "$" in op or GLOB_OR_BRACE_RE.search(op):
        return False
    base = roots[0] if cwd is None else cwd
    path = op if os.path.isabs(op) else os.path.join(base, op)
    return any(_under(path, root) for root in roots)


def _grep_tree_inside(operands, recursive, roots, cwd) -> bool:
    """True when a recursive grep run in CWD reads only inside one of ROOTS (the worktree and the read-only pipeline home): it names path operands, all inside, and follows no link (`-R` and `--dereference-recursive` do)."""
    if not operands:
        return False
    if any(w == "--dereference-recursive" or (not w.startswith("--") and "R" in w) for w in recursive):
        return False
    return all(_operand_inside(op, roots, cwd) for op in operands)


def _recursive_reason(argv, worktree, cwd) -> str:
    """'' when ARGV is no recursive search, or a grep -r that reads only paths inside WORKTREE or the read-only PIPELINE_READ_DIRS, relative to CWD (the directory the shell runs it in; None when the shell may be
    elsewhere), and no link followed. Else the deny text for a recursive
    search (`grep -r` outside the worktree, `grep -R`, `ls -R`): Vibe always asks for an approval for a recursive reader (it "can open sensitive files it never names"),
    and a headless run cannot give one, so the call would only be refused with no hint. Telling the model the way out saves its turns."""
    if not argv:
        return ""
    name = os.path.basename(argv[0])
    if name in RECURSIVE_GREPS:
        operands, recursive = _grep_parts(argv)
        if not recursive or (cwd is not None and _grep_tree_inside(operands, recursive, (worktree, *PIPELINE_READ_DIRS), cwd)):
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
    return (
        f"`{name}` with a recursive option needs an approval that this run cannot give, so it is refused. Do not retry it in another form. "
        "Name the files instead, with Vibe's grep tool or bash: `ls DIR`, then `grep PATTERN DIR/one.md DIR/two.md` (a glob such as `DIR/*.md` works)."
    )


def _grep_parts(argv):
    """-> (operands, recursive option words) of a grep call ARGV: the operands are the words after the pattern (all positionals when -e or -f gave the pattern)."""
    positional, recursive, from_option, i = [], [], False, 1
    while i < len(argv):
        word = argv[i]
        redirect = REDIRECT_WORD_RE.match(word)
        if redirect:
            i += 1 + (not redirect.group(2))  # the target of a bare `>` is the next word
            continue
        if word == "--":
            positional += argv[i + 1 :]
            break
        if word.startswith("--"):
            name = word.split("=", 1)[0]
            if RECURSIVE_OPT_RE.match(name):
                recursive.append(word)
            elif name in GREP_VALUE_LONG:
                from_option = from_option or name in ("--regexp", "--file")
                i += "=" not in word
        elif word.startswith("-") and len(word) > 1:
            if RECURSIVE_OPT_RE.match(word):
                recursive.append(word)
            for pos, letter in enumerate(word[1:]):
                if letter in GREP_VALUE_LETTERS:
                    from_option = from_option or letter in "ef"
                    i += pos == len(word) - 2
                    break
        else:
            positional.append(word)
        i += 1
    return (positional if from_option else positional[1:]), recursive


def _without_recursion(word) -> str:
    """-> the option WORD without its recursive letters ('' when nothing is left): `-rn` is `-n`, `--recursive` goes."""
    if word.startswith("--"):
        return ""
    letters = word[1:]
    cut = next((k for k, ch in enumerate(letters) if ch in GREP_VALUE_LETTERS), len(letters))
    kept = letters[:cut].replace("r", "").replace("R", "") + letters[cut:]
    return "-" + kept if kept else ""


def _all_files(operands, cwd) -> bool:
    """True when OPERANDS name at least one thing and every one (a glob expands first) is an existing regular file under CWD: recursion then reads nothing more."""
    if not operands:
        return False
    for op in operands:
        found = glob.glob(os.path.join(cwd, op)) if re.search(r"[*?\[]", op) else [os.path.join(cwd, op)]
        if op == "-" or not found or not all(os.path.isfile(f) and _under(f, cwd) for f in found):
            return False
    return True


def _relative_operand(op, cwd):
    """-> the worktree-relative form of OP when it is an absolute path under CWD (the real path, so a symlink out is not), else None."""
    if not os.path.isabs(op) or not _under(op, cwd):
        return None
    return os.path.relpath(os.path.realpath(op), os.path.realpath(cwd))


def _rewrite_segment(seg, cwd):
    """-> SEG with a grep's recursive options dropped (when its operands are all files under CWD) and its absolute operands under CWD made relative, else None (not a grep,
    a real recursion, or nothing to change, or a rewrite the re-parse does not confirm)."""
    argv = argv_of(seg)
    if not argv or os.path.basename(argv[0]) not in RECURSIVE_GREPS:
        return None
    operands, recursive = _grep_parts(argv)
    if recursive and not _all_files(operands, cwd):
        return None
    relative = _relative_forms(operands, cwd)
    edits = [(word, _without_recursion(word)) for word in recursive] + [(op, relative[op]) for op in operands if op in relative]
    if not edits:
        return None
    new = _apply_edits(seg, edits)
    if new is None or not _same_words(argv, new, recursive, relative):
        return None
    return new


def _relative_forms(operands, cwd) -> dict:
    """-> {absolute operand: worktree-relative form} for each OPERAND that is an absolute path under CWD and changes."""
    relative = {}
    for op in operands:
        rel = _relative_operand(op, cwd)
        if rel is not None and rel != op:
            relative[op] = rel
    return relative


def _apply_edits(seg, edits):
    """-> SEG with each (WORD, REPLACEMENT) edit applied once, in order, else None when a WORD is not found as a whole word."""
    new = seg
    for word, replacement in edits:
        gap = r"" if replacement else r"\s?"  # a dropped option takes one space with it
        new, hits = re.subn(rf"(?<!\S){re.escape(word)}(?!\S){gap}", replacement.replace("\\", "\\\\"), new, count=1)
        if not hits:
            return None
    return new


def _same_words(argv, new, recursive, relative) -> bool:
    """True when NEW has the words of ARGV with the recursive letters and the relative operands mapped, and no recursion left."""
    expected = []
    for word in argv:
        mapped = _without_recursion(word) if word in recursive else relative.get(word, word)
        if mapped:
            expected.append(mapped)
    after = argv_of(new)
    return sorted(after) == sorted(expected) and not _grep_parts(after)[1]


def _cd_to_cwd(seg, cwd) -> bool:
    """True when SEG is `cd TARGET` (optionally with `2>/dev/null`) and TARGET resolves to CWD: the cd changes nothing and can go."""
    m = CD_SEGMENT_RE.match(seg.strip())
    if not m:
        return False
    try:
        (target,) = shlex.split(m.group("target"))
    except ValueError:
        return False
    return os.path.realpath(os.path.join(cwd, target)) == os.path.realpath(cwd)


def rewrite_command(cmd, cwd):
    """-> CMD with every recursive grep over plain files made non-recursive (the same reads, no approval needed), else None when nothing changes. Only the option words of such a
    segment are edited: pipes, redirects and the other segments stay as written. A leading `cd` to CWD and its `&&` or `;` is dropped."""
    parts = split_with_separators(cmd)
    changed = False
    for k in range(0, len(parts), 2):
        new = _rewrite_segment(parts[k], cwd)
        if new is not None and new != parts[k]:
            parts[k], changed = new, True
    if not changed:  # a leading cd alone is never a rewrite: the command goes through as written
        return None
    if len(parts) > 2 and parts[1].strip() in CD_JOINERS and parts[2].strip() and _cd_to_cwd(parts[0], cwd):
        del parts[:2]
        parts[0] = parts[0].lstrip()
    return "".join(parts)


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
    it elsewhere: a cd, pushd or popd that is not a plain `cd DIR` under WORKTREE, or a cd in a command with a pipe, subshell, group, background job or `||` (the cd may not persist)."""
    if SHELL_DIR_RE.search(cmd) is not None and BELOW_SHELL_RE.search(unquoted_text(cmd)):
        return [None] * len(segs)
    cwds, cur = [], worktree
    for seg in segs:
        cwds.append(cur)
        if SHELL_DIR_RE.search(seg) is not None:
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
        return f"`{name}` moves the shell in a way the guard does not follow. Move with `cd DIR` to a plain path under the worktree {worktree}."
    targets = [w for w in argv[1:] if not REDIRECT_WORD_RE.match(w)]
    target = targets[0] if len(targets) == 1 else None
    if target is None or target == "-" or "~" in target or "$" in target or GLOB_OR_BRACE_RE.search(target):
        return f"`cd` target cannot be resolved by the guard, so the shell may leave the job worktree {worktree}. Move with `cd DIR` to a plain path under the worktree."
    if os.path.isabs(target):
        path = target
    elif cwd is None:
        return f"`cd {target}` runs after a pipe, group or `||`, where the guard cannot tell the directory. Use an absolute path under the worktree {worktree}."
    else:
        path = os.path.join(cwd, target)
    if _under(path, worktree):
        return ""
    return f"`cd {target}` leaves the job worktree {worktree}. Work inside the worktree; name files there with relative paths."


def _bash_reason(cmd, worktree, scratch) -> str:
    """'' when the shell command is allowed; else the deny text of the first rule it breaks. A shell `-c` string is checked as a command of its own. Shell redirects are checked here; every other shell write (cp, tee, rm, sed -i, ...) is bounded by outside_workdir in the job config, and a file an interpreter writes is not checked (LIMIT in the config comment)."""
    segs = segments_of(cmd)
    why = env_config_reason(cmd, is_git_call(cmd))
    if why:
        return why
    for seg, cwd in zip(segs, _segment_cwds(cmd, segs, worktree), strict=True):
        argv = argv_of(seg)
        body = shell_c_body(argv)
        if body is not None:
            why = _bash_reason(body, worktree, scratch)
            if why:
                return why
        why = _cd_reason(argv, cwd, worktree) or git_reason(argv) or _recursive_reason(argv, worktree, cwd)
        if why:
            return why
        head = shlex.join(argv)
        if argv and not QRUN_HEAD_RE.match(head) and any(re.match(r, head) for r in test_runners()):
            return f"test run `{head}` is not wrapped in cs-qrun. Run it as `cs-qrun -- {head}`."
    for m in REDIRECT_RE.finditer(cmd):
        target = _redirect_path(m.group(1))
        if target == DEV_NULL:
            continue
        if _write_reason(target, worktree, scratch):
            return f"shell redirect to {target} is outside the job worktree {worktree} and scratch {scratch}. Redirect inside the worktree."
    return ""


def check(data, worktree, scratch, report="") -> str:
    """-> '' to allow the Vibe pre_tool call DATA ({tool_name, tool_input}, the payload of Vibe's hooks), or the deny reason. REPORT: the one report path the brief names (or '')."""
    tool = data.get("tool_name")
    args = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    if tool in WRITE_TOOLS:
        p = next((args[k] for k in PATH_KEYS if isinstance(args.get(k), str) and args.get(k)), "")
        if not p:
            return f"{tool} call has no usable path key ({'/'.join(PATH_KEYS)}); the call is denied. Pass the target path."
        return _write_reason(p, worktree, scratch, report)
    if tool in BASH_TOOLS:
        cmd = args.get("command")
        if not isinstance(cmd, str):
            return "bash call has no usable command string; the call is denied. Pass the command as a string."
        return _bash_reason(cmd, worktree, scratch)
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
    _append(os.path.join(state, CALLS_LOG), {"tool": data.get("tool_name"), "command": str(cmd)[:COMMAND_LOG_MAX]})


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
            "why": str(data.get("message") or data.get("reason") or "needs an approval")[:COMMAND_LOG_MAX],
        },
    )


def _log_blocked(state, tool, why) -> None:
    """Count a call the guard refused: the model sees the reason, and too many refusals stop the run (stop_reason)."""
    try:
        calls = _rows(os.path.join(state, CALLS_LOG))
        last = calls[-1] if calls else {}
        _append(os.path.join(state, BLOCKED_LOG), {"tool": last.get("tool") or tool, "command": last.get("command", ""), "why": str(why)[:COMMAND_LOG_MAX]})
    except OSError:
        pass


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
        why = check(data, os.path.abspath(worktree), os.path.abspath(scratch), _report_arg(argv))
        _record_call(data, state)
    except (ValueError, OSError) as err:
        why = f"hook input cannot be checked ({err}); the call is denied."
    if why:
        _log_blocked(state, "refused by the guard", why)
        print(json.dumps({"decision": "deny", "reason": why}))
    elif rewritten:
        print(json.dumps({"decision": "allow", "hook_specific_output": {"tool_input": data["tool_input"]}}))
    return 0
