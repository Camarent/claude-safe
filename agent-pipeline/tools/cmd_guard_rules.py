"""cmd_guard rules: the sed and servectl rules that cmd_guard.py used to hold, with the ASSIGN_WORDS constant and the parse helper they call,
moved unchanged. cmd_guard.py imports every name defined here, so the hook entry and its tests keep their imports. This module never imports cmd_guard.
"""

import functools
import os
import re
import shlex

from pipeline.command_wrap import bare_command, is_snip, layers, segment_layers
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
    CS_PLAN,
    GIT_PLAIN_READS,
    QRUN_FOLLOWERS,
    QRUN_WRAPPER,
    SED_PRINT_SCRIPT,
    SED_QUOTED_SCRIPT,
    SERVE_SCRIPT,
    SERVE_SUBCOMMANDS,
    SERVE_WRAPPER,
    SOURCE_RUNNERS,
    SOURCE_SCRIPTS,
    SOURCE_TOOLS,
    TOOLS_DIR,
)
from pipeline.qrun_chain import REDIRECT, read_head
from pipeline.serve_rule import start_refusal
from sed_forms import sed_call, sed_is_print

WORD_END = r"(?=[\s;&|()<>]|$)"  # `>&1.txt` and `>/dev/null.txt` name a file
STREAM_JOIN = re.compile(rf"\s\d?>&\d{WORD_END}")  # `2>&1`
BENIGN_REDIRECT = re.compile(rf"{STREAM_JOIN.pattern}|\s\d?>\s*/dev/null{WORD_END}")  # a redirect that writes no file
ASSIGN_WORDS = {"export", "declare", "typeset", "local", "readonly"}


def parse(seg):
    """-> (env_prefix, command head, assigns) for one command segment."""
    head, env = read_head(seg)
    words = head.split()
    if not words:
        return env, "", env
    assigns = words[0] in ASSIGN_WORDS and any("=" in w for w in words[1:])
    return env, head, assigns


def sed_why(segs):
    """-> deny reason for a `sed -n` call whose script does not only print (`N`, `N,M`, `N,+M`, `$`, `/re/`, `N~M` addresses with `p` or a `{...}` block of `p` and `d`; several print scripts go in several -e) or that has an option other than -e (-i, -f, -s, ...): no w/e/r/s commands. `sed -n` is the only form the default allowlist opens (SED_PRINT_ALLOW), so only it is checked here; any other sed form is left to the project's own allow rules. Else ''."""
    deny = "`sed -n` is allowed only to print lines (`sed -n 'A,Bp' <file>`, addresses N, N,M, N,+M, $, /re/, N~M with p; a script with other characters in single quotes; several print commands joined by ; or a newline, e.g. `sed -n '3p;7p' <file>`). Read a slice with the Read tool (offset, limit) and change files with the Edit tool."
    return deny if any(_sed_bad(seg) for seg in segs) else ""


def _sed_bad(seg):
    """-> True when SEG is a `sed -n` call (run through a wrapper too) whose script does not only print, or has an option other than -e or the quiet flag."""
    try:  # shell words, quotes removed, env prefix dropped: a quoted `;`, space or newline stays inside one script word
        words = next((call for call in layers(shlex.split(bare_command(seg))) if sed_call(call)), None)
    except ValueError:  # unbalanced quotes: a sed call like that is denied, any other segment is left alone
        return "sed" in seg
    if words is None:
        return False
    quoted = not _substitutes(seg) and not any(mark in _shell_text(seg) for mark in (*BACKLOG_EXPANSIONS, *BACKLOG_GLOB_CHARS))
    return not sed_is_print(words, SED_QUOTED_SCRIPT if quoted else SED_PRINT_SCRIPT)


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


def _runs_program(key, words):
    """-> True when WORDS, a call of KEY (a command name, or `git SUB`), holds an option that makes it run a program or rewrite files: a long option with a BACKLOG_RUN_OPTS prefix, a short cluster holding a BACKLOG_RUN_SHORT letter, or a BACKLOG_RUN_SUBS subcommand."""
    longs, shorts = BACKLOG_RUN_OPTS.get(key, ()), BACKLOG_RUN_SHORT.get(key, "")
    if any(w in BACKLOG_RUN_SUBS.get(key, ()) for w in words[1:]):  # any position: global options may come before the subcommand
        return True
    return any(w.startswith(longs) if w.startswith("--") else w.startswith("-") and any(c in w for c in shorts) for w in words[1:])


def _unwrap_wrappers(words):
    """-> WORDS past a leading `snip`, `snip run [--]` or `cs-qrun --` wrapper; WORDS unchanged when none."""
    if words and is_snip(words[0]):
        rest = words[2:] if words[1:2] == ["run"] else words[1:]
        return rest[1:] if words[1:3] == ["run", "--"] else rest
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
    """-> True when BARE (`_shell_text`) holds an output redirect (BACKLOG_WRITE_MARKS) or WORDS an option naming an output file (BACKLOG_WRITE_OPTS, `--output=FILE` and
    a shortened `--outp FILE` too)."""
    names = [w.split("=")[0] for w in words if w.startswith("--") and len(w) > len("--")]
    return any(mark in bare for mark in BACKLOG_WRITE_MARKS) or any(opt.startswith(name) for name in names for opt in BACKLOG_WRITE_OPTS)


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


def _shell_rewrites(name, bare):
    """-> True when BARE (`_shell_text`) of a call of NAME holds a BACKLOG_EXPANSIONS character, or a BACKLOG_GLOB_CHARS one in a command that is none of
    BACKLOG_GLOB_READERS: the words the command gets are not the words in the text."""
    return any(mark in bare for mark in (BACKLOG_EXPANSIONS if name in BACKLOG_GLOB_READERS else BACKLOG_EXPANSIONS + BACKLOG_GLOB_CHARS))


def _command_is_data(words, bare):
    """-> True when WORDS (at least a command word and a second word, wrappers removed) is an agent's own cs-backlog call, a cs-plan text
    subcommand (`_plan_writes_text`) or a reader call that runs no program, writes no output (BACKLOG_WRITE_MARKS, BACKLOG_WRITE_OPTS) and leaves no
    BACKLOG_EXPANSIONS character in BARE (`_shell_text`), nor a BACKLOG_GLOB_CHARS one unless it is a BACKLOG_GLOB_READERS command.
    Any other command gives False."""
    name, sub = os.path.basename(words[0]), words[1]
    if name == BACKLOG_WRAPPER:
        return sub in BACKLOG_AGENT_SUBCOMMANDS
    if _shell_rewrites(name, bare) or _writes_output(words, bare):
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
        return sed_is_print(words)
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


def _read_words(seg):
    """-> the words of SEG, quotes removed, past a leading `snip`; [] when a quote is left open."""
    try:
        words = shlex.split(seg)
    except ValueError:
        return []
    return _unwrap_wrappers(words) if words and is_snip(words[0]) else words


def read_name(seg):
    """-> the command word of SEG as it is written: a path, an env prefix or a wrapper other than `snip` is no name of a reader."""
    return next(iter(_read_words(seg)), "")


def is_plain_read(seg):
    """-> True when SEG, quotes kept, is one plain read: a call of QRUN_FOLLOWERS or a git call of GIT_PLAIN_READS, see read_name.
    It has no redirect, writes nothing, starts no program, and no variable or substitution changes its words."""
    words, bare = _read_words(seg), _shell_text(seg)
    if len(words) < _DATA_MIN_WORDS or words[0] not in ("git", *QRUN_FOLLOWERS) or _substitutes(seg) or REDIRECT.search(bare):
        return False
    if _shell_rewrites(words[0], bare) or _writes_output(words, bare):
        return False
    return _git_reads(words) if words[0] == "git" else _reader_is_data(words[0], words)


def _git_reads(words):
    """-> True when WORDS (`git ...`) is a call of GIT_PLAIN_READS with the options it may have, and starts no program."""
    sub = _git_sub(words)
    options = GIT_PLAIN_READS.get(sub)
    if options is None or _runs_program(f"git {sub}", words):
        return False
    given = [w for w in words[words.index(sub) + 1 :] if w.startswith("-")]
    return not options or (bool(given) and all(w in options for w in given))


@functools.cache  # each part of a command asks it of all parts
def _runs_shell(seg):
    """-> True when the command word of SEG, after wrappers, is a BACKLOG_SHELL_RUNNERS word (a shell or xargs) or an interpreter that reads its code from the
    input (`_runs_its_input`): it runs the text a reader prints. Unbalanced quotes give False (`_words_are_data` already judges such a segment as a command)."""
    return any(os.path.basename(words[0]) in BACKLOG_SHELL_RUNNERS or _runs_its_input(words) for words in segment_layers(seg))


def _unwrap_runner(words):
    """-> WORDS past a leading `snip run --` (the wrapper by its full path too), `cs-qrun --` and a SOURCE_RUNNERS call with harmless options only."""
    words = _unwrap_wrappers(words)
    sub, harmless = SOURCE_RUNNERS.get(words[0] if words else "", ("", ()))
    if not sub or words[1:2] != [sub]:
        return words
    at = 2
    while at < len(words) and words[at] in harmless:
        at += 1
    return words[at:]


def _option_known(word, options):
    """-> True when the option WORD is one of OPTIONS, in full: `--name`, `--name=value`, `-C`, `-C15`. A shortened or clustered option is none."""
    return word.partition("=")[0] in options or (word[:2] in options and not word.startswith("--") and word[2:].isdigit())


def _checks_source(words, segs):
    """-> True when WORDS, a command of SEGS, call a program of SOURCE_TOOLS with one of its subcommands and only its harmless options, or `python3 [-I]` with
    one of our SOURCE_SCRIPTS: it reads or formats the python files among its arguments, runs none of them and writes no other file. A program with a path
    counts only when no part of the command changes the folder."""
    match words:
        case ["python3", "-I", script, *_] | ["python3", script, *_] if not script.startswith("-"):
            return os.path.realpath(script) in {os.path.realpath(os.path.join(TOOLS_DIR, path)) for path in SOURCE_SCRIPTS}
        case [program, *args] if program in SOURCE_TOOLS:
            subs, options = SOURCE_TOOLS[program]
            if "/" in program and _folders(segs) != [os.getcwd()]:
                return False
            return (not subs or args[:1] in [[sub] for sub in subs]) and all(_option_known(w, options) for w in args if w.startswith("-"))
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
    return _checks_source(words, segs) or (len(words) >= _DATA_MIN_WORDS and _command_is_data(words, bare))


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
    words = next((call for call in segment_layers(seg) if os.path.basename(call[0]) == BACKLOG_PYTHON_WORD), None)
    if words is None:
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
