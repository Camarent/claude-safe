"""cmd_guard rules: the sed and servectl rules that cmd_guard.py used to hold, with the ASSIGN_WORDS constant and the parse helper they call,
moved unchanged. cmd_guard.py imports every name defined here, so the hook entry and its tests keep their imports. This module never imports cmd_guard.
"""

import os
import re
import shlex

from pipeline.configuration import (
    BACKLOG_AGENT_SUBCOMMANDS,
    BACKLOG_EXPANSIONS,
    BACKLOG_FIND_RUN,
    BACKLOG_GIT_DIR_OPT,
    BACKLOG_GIT_FLAG_OPTS,
    BACKLOG_GIT_READERS,
    BACKLOG_GLOB_CHARS,
    BACKLOG_GLOB_READERS,
    BACKLOG_INTERPRETER_CODE_OPTS,
    BACKLOG_INTERPRETER_VALUE_OPTS,
    BACKLOG_LOOP_FORWARDER,
    BACKLOG_LOOP_SCRIPT,
    BACKLOG_LOOP_WRAPPER,
    BACKLOG_OLD_SCRIPT,
    BACKLOG_PLAN_CMD_NAME,
    BACKLOG_PLAN_PYTHON,
    BACKLOG_PLAN_PYTHON_ISOLATED,
    BACKLOG_PLAN_SCRIPT,
    BACKLOG_PLAN_SCRIPT_DIR,
    BACKLOG_PLAN_TEXT_SUBS,
    BACKLOG_PYTHON_MODULE_FLAG,
    BACKLOG_PYTHON_TEXT_FLAG,
    BACKLOG_PYTHON_WORD,
    BACKLOG_READERS,
    BACKLOG_RUN_OPTS,
    BACKLOG_RUN_SHORT,
    BACKLOG_RUN_SUBS,
    BACKLOG_SCRIPT,
    BACKLOG_SHELL_RUNNERS,
    BACKLOG_STDIN_INTERPRETERS,
    BACKLOG_STDIN_WORDS,
    BACKLOG_STORE_NAMES,
    BACKLOG_TOOL_NEIGHBOUR,
    BACKLOG_WRAPPER,
    BACKLOG_WRITE_MARKS,
    BACKLOG_WRITE_OPTS,
    BUSY_LOOP_NOOP,
    BUSY_LOOP_WAIT,
    CS_PLAN,
    QRUN_WRAPPER,
    SED_PRINT_SCRIPT,
    SED_QUOTED_SCRIPT,
    SERVE_SCRIPT,
    SERVE_SUBCOMMANDS,
    SERVE_WRAPPER,
    SNIP_WRAPPER,
    SOURCE_RUNNERS,
    SOURCE_SCRIPTS,
    SOURCE_TOOL_REFUSED_OPTS,
    SOURCE_TOOLS,
)
from pipeline.qrun_chain import strip_prefix
from pipeline.serve_rule import start_refusal

BENIGN_REDIRECT = re.compile(r"\s\d?>&\d\b|\s\d?>\s*/dev/null\b")  # a redirect that writes no file
ASSIGN_WORDS = {"export", "declare", "typeset", "local", "readonly"}
# a while, until or C-style for loop: its head, then its body between `do` and `done`; head and body stop at the next `do`, so a nested loop is matched on its own
BUSY_LOOP = re.compile(
    r"(?:^|[;&|\n({)!]|\b(?:then|do|else)\b)\s*(?:time(?:\s+-p)?\s+)?(?:(?:while|until)\b|for\s*\(\([^)]*\)\))(?P<head>(?:(?!\bdo\b).)*?)\bdo\b(?P<body>(?:(?!\bdo\b).)*?)\bdone(?![\w.-])",
    re.S,
)
BUSY_LOOP_QUOTED = re.compile(
    r"'[^']*'|\"[^\"]*\"|(?P<comment>(?<![^\s;&|(])#[^\n]*)"
)  # a quoted span or a comment: not shell code, so busy_loop_why blanks it
# a BUSY_LOOP_WAIT word run as a command in a loop head: at the head start or after a separator or `!`, behind any `NAME=value` prefixes
BUSY_LOOP_HEAD_WAIT = re.compile(r"(?:^|[;&|(!\n])\s*(?:\w+=\S*\s+)*(?:" + "|".join(sorted(BUSY_LOOP_WAIT)) + r")(?![\w.-])")


def parse(seg):
    """-> (env_prefix, command head, assigns) for one command segment."""
    words, env = strip_prefix(seg.lstrip("({ ").split())
    if not words:
        return env, "", env
    assigns = words[0] in ASSIGN_WORDS and any("=" in w for w in words[1:])
    return env, " ".join(words), assigns


def _quiet_flag(w):
    """-> True when word W is a quiet option (`-n`, `--quiet`, `--silent`) or a short cluster holding n (`-ne`): such a sed call is checked here."""
    return w in ("-n", "--quiet", "--silent") or (w.startswith("-") and not w.startswith("--") and "n" in w)


def _sed_scripts(args):
    """-> the script texts of `sed -n ARGS`: each `-e SCRIPT`, else the first operand; None when ARGS holds an option other than -e or the quiet flag."""
    scripts, operands, it = [], [], iter(args)
    for w in it:
        if w == "-e":
            scripts.append(next(it, ""))
        elif w in ("-n", "--quiet", "--silent"):
            continue
        elif w.startswith("-"):
            return None
        else:
            operands.append(w)
    if not scripts:
        if not operands:
            return None
        scripts = [operands.pop(0)]
    return scripts


def sed_why(segs):
    """-> deny reason for a `sed -n` call whose script does not only print (`N`, `N,M`, `N,+M`, `$`, `/re/`, `N~M` addresses with `p` or a `{...}` block of `p` and `d`; several print scripts go in several -e) or that has an option other than -e (-i, -f, -s, ...): no w/e/r/s commands. `sed -n` is the only form the default allowlist opens (SED_PRINT_ALLOW), so only it is checked here; any other sed form is left to the project's own allow rules. Else ''."""
    deny = "`sed -n` is allowed only to print lines (`sed -n 'A,Bp' <file>`, addresses N, N,M, N,+M, $, /re/, N~M with p; a script with other characters in single quotes; several print commands joined by ; or a newline, e.g. `sed -n '3p;7p' <file>`). Read a slice with the Read tool (offset, limit) and change files with the Edit tool."
    return deny if any(_sed_bad(seg) for seg in segs) else ""


def _sed_bad(seg):
    """-> True when SEG is a `sed -n` call (run through `snip run` too) whose script does not only print, or has an option other than -e or the quiet flag."""
    try:  # shell words, quotes removed, env prefix dropped: a quoted `;`, space or newline stays inside one script word
        words, _env = strip_prefix(shlex.split(seg.lstrip("({ ")))
    except ValueError:  # unbalanced quotes: a sed call like that is denied, any other segment is left alone
        return "sed" in seg
    match words:
        case [first, "run", "--", *rest] if os.path.basename(first) == "snip":
            words = rest
        case [first, "run", *rest] if os.path.basename(first) == "snip" and rest:
            words = rest
    if not _sed_call(words):
        return False
    quoted = not _substitutes(seg) and not any(mark in _shell_text(seg) for mark in (*BACKLOG_EXPANSIONS, *BACKLOG_GLOB_CHARS))
    return not _sed_is_print(words, SED_QUOTED_SCRIPT if quoted else SED_PRINT_SCRIPT)


def busy_loop_why(text):
    """-> deny reason when TEXT (the strip_quotes form of a command) holds a loop whose body does no work:
    empty, or only BUSY_LOOP_NOOP words, each cut at ; & or newline. A loop whose head runs a waiting
    command (BUSY_LOOP_WAIT), or whose body sleeps or does work, passes; quoted text and comments are
    no loop and no work. Else ''."""
    bare = BUSY_LOOP_QUOTED.sub(lambda span: "" if span.group("comment") else "_" * len(span.group(0)), text)
    for loop in BUSY_LOOP.finditer(bare):
        if BUSY_LOOP_HEAD_WAIT.search(loop.group("head")):
            continue
        parts = [part.strip() for part in re.split(r"[;&\n]", loop.group("body"))]
        if all(not part or part in BUSY_LOOP_NOOP for part in parts):
            return (
                "A loop whose body does no work spins the CPU. To wait, end the turn and take the background command's notification, or use a loop that sleeps between checks "
                "(`until <test>; do sleep <seconds>; done`)."
            )
    return ""


def servectl_why(segs):
    """-> deny reason for a servectl call whose subcommand is not start, stop or list, or whose `start --` command is not allowed (serve_rule.py, the same rule the tool enforces), else ''. A command that only reads or checks the file (`_only_names`) is no call."""
    for seg in segs:
        if _only_names(seg, segs):
            continue
        words = [w.strip("\"'") for w in parse(seg)[1].split()]
        at = next((i for i, w in enumerate(words) if os.path.basename(w) in (SERVE_WRAPPER, SERVE_SCRIPT)), None)
        if at is None:
            continue
        sub = words[at + 1] if at + 1 < len(words) else ""
        if sub not in SERVE_SUBCOMMANDS:
            return (
                f"servectl takes only {', '.join(SERVE_SUBCOMMANDS)}: `{SERVE_WRAPPER} start --ttl S -- <command>`, `{SERVE_WRAPPER} stop`, `{SERVE_WRAPPER} list`. "
                "Never kill or pkill the server; `stop` ends it."
            )
        if sub == "start" and "--" in words[at:]:
            inner = words[words.index("--", at) + 1 :]
            why = start_refusal(inner, os.getcwd())  # same rule as servectl.py start
            if why:
                return f"{why} Denied by cmd_guard before it reaches servectl."
    return ""


BACKLOG_TOKEN = re.compile(r"[^\s()`'\"$;&|<>{}]+")  # a shell word, cut at quotes, substitution and operator characters
BACKLOG_SUBSTITUTIONS = ("$(", "`", "<(", ">(", "<<")  # text that runs a command from inside an argument, or feeds a here-string or heredoc into one
BACKLOG_QUOTED = re.compile(r'''\\.|'[^']*'|"(?:\\.|[^"\\])*"''')  # an escaped character or a quoted span
BACKLOG_ANSI_QUOTE = "$'"  # opens an ANSI-C string: a backslash-quote does not end it, so BACKLOG_QUOTED cannot read it
BACKLOG_REFLOG = re.compile(r"@\{\d+\}")  # a git reflog selector (HEAD@{1}): no brace expansion


def _git_sub(words):
    """-> the git subcommand of WORDS (`git ...`), past the global options BACKLOG_GIT_DIR_OPT (with its path) and BACKLOG_GIT_FLAG_OPTS; "" when none. `git -c` is not skipped: it stays the subcommand, so it is denied."""
    at = 1
    while at < len(words):
        if words[at] == BACKLOG_GIT_DIR_OPT:
            at += 2
        elif words[at] in BACKLOG_GIT_FLAG_OPTS:
            at += 1
        else:
            break
    return words[at] if at < len(words) else ""


def _sed_call(words):
    """-> True when WORDS (`sed ...`, quotes already removed by shlex) is a `sed -n` call: a quiet flag among its options."""
    return bool(words) and os.path.basename(words[0]) == "sed" and any(_quiet_flag(w) for w in words[1:])


def _sed_is_print(words, allowed=SED_PRINT_SCRIPT):
    """-> True when WORDS (`sed ...`) is a `sed -n` call whose scripts are print commands only (the pattern ALLOWED): it reads its files and changes none.
    Any other sed call gives False."""
    if not _sed_call(words):
        return False
    scripts = _sed_scripts(words[1:])
    return scripts is not None and all(
        re.fullmatch(allowed, s) for s in scripts
    )  # print commands only, joined by ; or newline; any other command denies


def _runs_program(key, words):
    """-> True when WORDS, a call of KEY (a command name, or `git SUB`), holds an option that makes it run a program or rewrite files: a long option with a BACKLOG_RUN_OPTS prefix, a short cluster holding a BACKLOG_RUN_SHORT letter, or a BACKLOG_RUN_SUBS subcommand."""
    longs, shorts = BACKLOG_RUN_OPTS.get(key, ()), BACKLOG_RUN_SHORT.get(key, "")
    if any(w in BACKLOG_RUN_SUBS.get(key, ()) for w in words[1:]):  # any position: global options may come before the subcommand
        return True
    return any(w.startswith(longs) if w.startswith("--") else w.startswith("-") and any(c in w for c in shorts) for w in words[1:])


def _unwrap_wrappers(words):
    """-> WORDS past a leading `snip`, `snip run [--]` or `cs-qrun --` wrapper; WORDS unchanged when none."""
    if words[:2] == ["snip", "run"]:
        return words[3:] if words[2:3] == ["--"] else words[2:]
    if words[:1] == ["snip"]:
        return words[1:]
    if words[:2] == [QRUN_WRAPPER, "--"]:
        return words[2:]
    return words


def _shell_text(seg):
    """-> SEG as far as the shell still rewrites it: quoted spans, escaped characters, reflog selectors and BENIGN_REDIRECT redirects blanked; a double-quoted span that holds `$` stays as `$`."""

    def blank(m):
        span = m.group(0)
        return "$" if span[0] == '"' and "$" in re.sub(r"\\.", "", span) else "_"

    return BENIGN_REDIRECT.sub(" ", BACKLOG_REFLOG.sub("_", BACKLOG_QUOTED.sub(blank, seg)))


def _writes_output(words, bare):
    """-> True when BARE (`_shell_text`) holds an output redirect (BACKLOG_WRITE_MARKS) or WORDS an option naming an output file (BACKLOG_WRITE_OPTS, `--output=FILE` too)."""
    return any(mark in bare for mark in BACKLOG_WRITE_MARKS) or any(w.split("=")[0] in BACKLOG_WRITE_OPTS for w in words)


def _plan_sub(words):
    """-> the cs-plan subcommand of WORDS when they are a cs-plan call (`cs-plan SUB`) or a direct plan script call
    (`python3 [-I] .../tools/plan.py SUB`); "" otherwise."""
    if words[0] in (
        BACKLOG_PLAN_CMD_NAME,
        CS_PLAN,
    ):  # the bare wrapper word or its installed full path: an executable of that name at any other path is not the plan tool
        return words[1]
    name = os.path.basename(words[0])
    rest = words[1:]
    if name == BACKLOG_PLAN_PYTHON and rest[:1] == [BACKLOG_PLAN_PYTHON_ISOLATED]:
        rest = rest[1:]
    if name != BACKLOG_PLAN_PYTHON or not rest[1:]:
        return ""
    script = rest[0]
    if os.path.basename(script) != BACKLOG_PLAN_SCRIPT or os.path.basename(os.path.dirname(script)) != BACKLOG_PLAN_SCRIPT_DIR:
        return ""
    return rest[1]


def _plan_writes_text(words):
    """-> True when WORDS is a cs-plan call whose subcommand only writes plan text (BACKLOG_PLAN_TEXT_SUBS, `_plan_sub`): its arguments name the
    backlog tools as text, they run nothing. `check` and `run` stay judged as commands."""
    return _plan_sub(words) in BACKLOG_PLAN_TEXT_SUBS


def _command_is_data(words, bare):
    """-> True when WORDS (at least a command word and a second word, wrappers removed) is an agent's own cs-backlog call, a cs-plan text
    subcommand (`_plan_writes_text`) or a reader call that runs no program, writes no output (BACKLOG_WRITE_MARKS, BACKLOG_WRITE_OPTS) and leaves no
    BACKLOG_EXPANSIONS character in BARE (`_shell_text`), nor a BACKLOG_GLOB_CHARS one unless it is a BACKLOG_GLOB_READERS command.
    Any other command gives False."""
    name, sub = os.path.basename(words[0]), words[1]
    if name == BACKLOG_WRAPPER:
        return sub in BACKLOG_AGENT_SUBCOMMANDS
    marks = BACKLOG_EXPANSIONS if name in BACKLOG_GLOB_READERS else BACKLOG_EXPANSIONS + BACKLOG_GLOB_CHARS
    if any(mark in bare for mark in marks) or _writes_output(words, bare):
        return False
    if _plan_writes_text(words):
        return True
    if name == "git":
        git_sub = _git_sub(words)
        return git_sub in BACKLOG_GIT_READERS and not _runs_program(f"git {git_sub}", words)
    return _reader_is_data(name, words)


def _reader_is_data(name, words):
    """-> True when the reader command NAME with WORDS runs no program and writes no output."""
    if name == "sed":
        return _sed_is_print(words)
    if name == "find":
        return not any(w in BACKLOG_FIND_RUN for w in words)
    return name in BACKLOG_READERS and not _runs_program(name, words)


_DATA_MIN_WORDS = 2  # a command word and at least one argument


def _substitutes(seg):
    """-> True when the shell runs a command from inside an argument of SEG (BACKLOG_SUBSTITUTIONS): it runs nothing inside single quotes, so a backtick
    there is text; inside double quotes it does."""
    live = seg if BACKLOG_ANSI_QUOTE in seg else BACKLOG_QUOTED.sub(lambda m: "_" if m.group(0)[0] == "'" else m.group(0), seg)
    return any(mark in live for mark in BACKLOG_SUBSTITUTIONS)


def _words_are_data(seg):
    """-> True when the backlog.md tool names in SEG are only arguments: SEG holds no substitution and its command is a known reader
    (BACKLOG_READERS, `git` with a BACKLOG_GIT_READERS subcommand, `sed -n` print-only, `find` without a BACKLOG_FIND_RUN option; none of them runs a program
    through a BACKLOG_RUN_OPTS or BACKLOG_RUN_SHORT option, and the shell rewrites nothing that matters, see `_command_is_data`) or an agent's own cs-backlog call,
    each optionally behind `snip`, `snip run [--]` or `cs-qrun --`. The words come from shlex, so quotes and escapes resolve as the shell resolves them; unbalanced quotes give False."""
    if _substitutes(seg):
        return False
    try:
        words = _unwrap_wrappers(shlex.split(seg))
    except ValueError:  # unbalanced quotes: the segment is judged as a command
        return False
    return len(words) >= _DATA_MIN_WORDS and _command_is_data(words, _shell_text(seg))


def _runs_shell(seg):
    """-> True when the command word of SEG, after wrappers, is a BACKLOG_SHELL_RUNNERS word (a shell or xargs) or an interpreter that reads its code from the
    input (`_runs_its_input`): it runs the text a reader prints. Unbalanced quotes give False (`_words_are_data` already judges such a segment as a command)."""
    try:
        words = _unwrap_wrappers(shlex.split(seg))
    except ValueError:
        return False
    if not words:
        return False
    return os.path.basename(words[0]) in BACKLOG_SHELL_RUNNERS or _runs_its_input(words)


def _unwrap_runner(words):
    """-> WORDS past a leading `snip run --` (the wrapper by its full path too), `cs-qrun --` and a SOURCE_RUNNERS call with harmless options only."""
    if words and os.path.basename(words[0]) == SNIP_WRAPPER:
        words = [SNIP_WRAPPER, *words[1:]]
    words = _unwrap_wrappers(words)
    sub, harmless = SOURCE_RUNNERS.get(words[0] if words else "", ("", ()))
    if not sub or words[1:2] != [sub]:
        return words
    at = 2
    while at < len(words) and words[at] in harmless:
        at += 1
    return words[at:]


def _checks_source(words):
    """-> True when WORDS call a program of SOURCE_TOOLS with one of its subcommands, or `python3 [-I]` with a script of SOURCE_SCRIPTS: it reads or formats
    the python files among its arguments and runs none of them."""
    match words:
        case ["python3", "-I", script, *_] | ["python3", script, *_] if script.endswith(tuple(f"/{path}" for path in SOURCE_SCRIPTS)):
            return True
        case [program, *args] if program in SOURCE_TOOLS:
            subs = SOURCE_TOOLS[program]
            return (not subs or args[:1] in [[sub] for sub in subs]) and not any(w.startswith(SOURCE_TOOL_REFUSED_OPTS) for w in args)
    return False


def _only_names(seg, segs):
    """-> True when SEG, one of the segments SEGS of a command, names a tool file only as an argument of a program that reads, checks or formats it
    (`_words_are_data`, `_checks_source`). False when the shell expands something in it, when it redirects its output to a file, and when any segment runs its
    input as code: the printed name or text could then start the tool."""
    if _substitutes(seg) or any(_runs_shell(other) for other in segs):
        return False
    if _words_are_data(seg):
        return True
    bare = _shell_text(seg)
    if any(mark in bare for mark in (*BACKLOG_EXPANSIONS, *BACKLOG_GLOB_CHARS, *BACKLOG_WRITE_MARKS)):
        return False
    try:
        words = _unwrap_runner(shlex.split(seg))
    except ValueError:
        return False
    return _checks_source(words) or (len(words) >= _DATA_MIN_WORDS and _command_is_data(words, bare))


INTERPRETER_VERSION = re.compile(r"[\d.]+$")


def _runs_its_input(words):
    """-> True when WORDS is an interpreter call (BACKLOG_STDIN_INTERPRETERS) that reads its code from the input: no script operand and no option that gives
    the code or a module.
    With one of these the input is data for that code, so the call passes."""
    name = INTERPRETER_VERSION.sub("", os.path.basename(words[0])).removesuffix("js")  # `python3.12` is python, `nodejs` is node
    letters = BACKLOG_STDIN_INTERPRETERS.get(name)
    if letters is None:
        return False
    value_opts = BACKLOG_INTERPRETER_VALUE_OPTS[name]
    args = iter(words[1:])
    for w in args:
        if w in value_opts:
            next(args, "")
        elif w in BACKLOG_STDIN_WORDS:
            return True
        elif w.startswith("--"):
            if w.partition("=")[0] in BACKLOG_INTERPRETER_CODE_OPTS:
                return False
        elif w[:2] in value_opts:
            continue  # `-Mstrict`, `-Werror`: the value is in the word
        elif not w.startswith("-") or any(c in w for c in letters):  # a script operand, or `-c TEXT`
            return False
    return True


LOOP_NAMES = (BACKLOG_LOOP_SCRIPT, BACKLOG_LOOP_FORWARDER, BACKLOG_LOOP_WRAPPER)  # every name that starts the unattended loop
OLD_NAMES = (BACKLOG_OLD_SCRIPT, BACKLOG_LOOP_FORWARDER)  # tool files of a checkout from before the rename, and names another project may use
TOOL_MODULES = tuple(os.path.splitext(name)[0] for name in (BACKLOG_SCRIPT, BACKLOG_LOOP_SCRIPT))  # as `python3 -m` names
OLD_MODULES = {os.path.splitext(name)[0]: name for name in OLD_NAMES}
_CHANGES_FOLDER = re.compile(r"\b(?:cd|pushd|chdir)\b|\benv\b.*\s-\w*C")
_MAX_FOLDERS = 64  # more folders than this are not followed
_PLAIN_CD = re.compile(r"(?:cd|pushd)\s+([\w./+@:,][\w./+@:,-]*)")


def _folders(segs):
    """-> the folders a command of SEGS may run in: the current one and the target of each plain `cd DIR`; None when a folder change cannot be read."""
    found = [os.getcwd()]
    for seg in segs:
        if not _CHANGES_FOLDER.search(seg):
            continue
        plain = _PLAIN_CD.fullmatch(seg.strip())
        if plain is None:
            return None
        found = list(dict.fromkeys([*found, *(os.path.normpath(os.path.join(folder, plain[1])) for folder in found)]))
        if len(found) > _MAX_FOLDERS:
            return None
    return found


def _is_foreign(path, segs):
    """-> True when PATH, whose last part is one of OLD_NAMES, is a file of another project: it exists from a folder of `_folders` and no folder holds one
    with our BACKLOG_TOOL_NEIGHBOUR beside it. False when that cannot be seen here (a missing file, a variable in the path, an unreadable folder change):
    it is then judged as ours."""
    folders = _folders(segs)
    files = [real for folder in folders or () if os.path.isfile(real := os.path.realpath(os.path.join(folder, path)))]
    return bool(files) and not any(os.path.exists(os.path.join(os.path.dirname(f), BACKLOG_TOOL_NEIGHBOUR)) for f in files)


def _backlog_words(segs):
    """-> (basename, text after the word) for every word of SEGS naming cs-backlog, its script (the old name too) or the loop (LOOP_NAMES); another project's file with an old name is none (`_is_foreign`), unless the segment only reads them (`_words_are_data`); the loop is not named by a segment that only checks or formats its file (`_only_names`). When any segment runs a shell or xargs (`_runs_shell`), no segment counts as data. Fails closed: an unknown command counts as running them."""
    names = (BACKLOG_WRAPPER, BACKLOG_SCRIPT, BACKLOG_OLD_SCRIPT, *LOOP_NAMES)
    piped_to_shell = any(_runs_shell(seg) for seg in segs)
    for seg in segs:
        if not piped_to_shell and _words_are_data(seg):
            continue
        for m in BACKLOG_TOKEN.finditer(seg):
            word = m.group(0).rsplit("=", 1)[-1].lstrip("!")  # `NAME=cs-backlog` env or git -c value, `!cs-backlog` git alias
            name = os.path.basename(word)
            if name in LOOP_NAMES and _only_names(seg, segs):
                continue
            whole = seg[: m.start()][-1:] not in ("$", "}", ")", "`")  # after one of these the word is the rest of a path the shell fills in
            if name in names and not (name in OLD_NAMES and whole and _is_foreign(word, segs)):
                yield name, seg[m.end() :]


def _runs_module(words, segs):
    """-> True when WORDS, a python3 call, runs a queue tool as a module (`-m NAME` or `-mNAME`); an old name of another project's file is none."""
    flag = BACKLOG_PYTHON_MODULE_FLAG
    names = {words[i + 1] if w == flag else w.removeprefix(flag) for i, w in enumerate(words) if w.startswith(flag) and (w != flag or i + 1 < len(words))}
    return any(name in names for name in TOOL_MODULES) or any(name in names and not _is_foreign(path, segs) for name, path in OLD_MODULES.items())


def _python_store_call(seg, segs):
    """-> True when SEG, one of SEGS, runs python3 (wrappers removed) against the queue store without a cs-backlog word:
    a `-c` text that names a BACKLOG_STORE_NAMES name, or a `-m` run of a tool file (`_runs_module`).
    Such a call is judged as one. Unbalanced quotes give False."""
    try:
        words = _unwrap_wrappers(shlex.split(seg))
    except ValueError:
        return False
    if not words or os.path.basename(words[0]) != BACKLOG_PYTHON_WORD:
        return False
    text_call = BACKLOG_PYTHON_TEXT_FLAG in words and any(name in w for w in words for name in BACKLOG_STORE_NAMES)
    return text_call or _runs_module(words, segs)


def backlog_why(segs):
    """-> deny reason for an agent's cs-backlog call (BACKLOG_WRAPPER or BACKLOG_SCRIPT) whose subcommand is not in BACKLOG_AGENT_SUBCOMMANDS, for a python3 `-c` text that names the queue store (BACKLOG_STORE_NAMES), or for any call of the unattended loop (LOOP_NAMES); else ''. Every such word counts wherever it stands, except in a reading command (`_backlog_words`). cmd_guard runs it for agent sessions only."""
    allowed = ", ".join(BACKLOG_AGENT_SUBCOMMANDS)
    found = list(_backlog_words(segs))
    if any(name in LOOP_NAMES for name, _ in found):
        return (
            "The backlog.md loop runs only from its timer, never from an agent session. Leave the loop alone and file the entry with `"
            + BACKLOG_WRAPPER
            + " add`."
        )
    if any(_python_store_call(seg, segs) for seg in segs):
        return (
            "An agent may not run python against the backlog.md queue store (" + ", ".join(BACKLOG_STORE_NAMES) + "). "
            "File an entry with `" + BACKLOG_WRAPPER + " add ...` and read the open ones with `" + BACKLOG_WRAPPER + " list`."
        )
    for _, rest in found:
        sub = re.split(r"[\s\"'`)]", rest.lstrip(" \t\"'`"), maxsplit=1)[0]  # the word after the name: quotes, backticks and `)` cut off
        if sub not in BACKLOG_AGENT_SUBCOMMANDS:
            return (
                f"An agent may run only {allowed} of cs-backlog: `{BACKLOG_WRAPPER} add ...` files a backlog.md entry, `{BACKLOG_WRAPPER} list` shows the open ones, `{BACKLOG_WRAPPER} seen ID ...` counts one that was met again. "
                "Other subcommands belong to the lead. A search or read that names these files passes only without `$`, a redirect to a file, "
                "a run or output option, or an unquoted glob outside " + ", ".join(BACKLOG_GLOB_READERS) + "."
            )
    return ""
