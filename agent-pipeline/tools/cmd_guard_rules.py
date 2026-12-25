"""cmd_guard rules: the sed and servectl rules that cmd_guard.py used to hold, with the ASSIGN_WORDS constant and the parse helper they call,
moved unchanged. cmd_guard.py imports every name defined here, so the hook entry and its tests keep their imports. This module never imports cmd_guard.
"""

import os
import re
import shlex

from pipeline.configuration import (
    BUSY_LOOP_NOOP,
    BUSY_LOOP_WAIT,
    LATER_AGENT_SUBCOMMANDS,
    LATER_EXPANSIONS,
    LATER_FIND_RUN,
    LATER_GIT_DIR_OPT,
    LATER_GIT_FLAG_OPTS,
    LATER_GIT_READERS,
    LATER_GLOB_CHARS,
    LATER_GLOB_READERS,
    LATER_LOOP_SCRIPT,
    LATER_READERS,
    LATER_RUN_OPTS,
    LATER_RUN_SHORT,
    LATER_RUN_SUBS,
    LATER_SCRIPT,
    LATER_WRAPPER,
    LATER_WRITE_MARKS,
    LATER_WRITE_OPTS,
    QRUN_WRAPPER,
    SED_PRINT_SCRIPT,
    SERVE_SCRIPT,
    SERVE_SUBCOMMANDS,
    SERVE_WRAPPER,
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
    """-> deny reason for a `sed -n` call whose script is not one print command (`N`, `N,M`, `$`, `/re/`, `N~M` addresses with `p`; several print scripts go in several -e) or that has an option other than -e (-i, -f, -s, ...): no w/e/r/s commands. `sed -n` is the only form the default allowlist opens (SED_PRINT_ALLOW), so only it is checked here; any other sed form is left to the project's own allow rules. Else ''."""
    deny = "`sed -n` is allowed only to print lines (`sed -n 'A,Bp' <file>`, addresses N, N,M, $, /re/, N~M with p; several print commands joined by ; or a newline, e.g. `sed -n '3p;7p' <file>`). Read a slice with the Read tool (offset, limit) and change files with the Edit tool."
    return deny if any(_sed_bad(seg) for seg in segs) else ""


def _sed_bad(seg):
    """-> True when SEG is a `sed -n` call (run through `snip run` too) whose script is not one print command, or has an option other than -e or the quiet flag."""
    try:  # shell words, quotes removed, env prefix dropped: a quoted `;`, space or newline stays inside one script word
        words, _env = strip_prefix(shlex.split(seg.lstrip("({ ")))
    except ValueError:  # unbalanced quotes: a sed call like that is denied, any other segment is left alone
        return "sed" in seg
    if len(words) > 2 and os.path.basename(words[0]) == "snip" and words[1] == "run":
        words = words[3:] if words[2] == "--" else words[2:]
    return _sed_call(words) and not _sed_is_print(words)


def busy_loop_why(text):
    """-> deny reason when TEXT (the strip_quotes form of a command) holds a loop whose body does no work: empty, or only BUSY_LOOP_NOOP words, each cut at ; & or newline. A loop whose head runs a waiting command (BUSY_LOOP_WAIT), or whose body sleeps or does work, passes; quoted text and comments are no loop and no work. Else ''."""
    bare = BUSY_LOOP_QUOTED.sub(lambda span: "" if span.group("comment") else "_" * len(span.group(0)), text)
    for loop in BUSY_LOOP.finditer(bare):
        if BUSY_LOOP_HEAD_WAIT.search(loop.group("head")):
            continue
        parts = [part.strip() for part in re.split(r"[;&\n]", loop.group("body"))]
        if all(not part or part in BUSY_LOOP_NOOP for part in parts):
            return (
                "A loop whose body does no work spins the CPU. To wait, use the Monitor tool, or a loop that sleeps between checks "
                "(`until <test>; do sleep <seconds>; done`)."
            )
    return ""


def servectl_why(segs):
    """-> deny reason for a servectl call whose subcommand is not start, stop or list, or whose `start --` command is not allowed (serve_rule.py, the same rule the tool enforces), else ''."""
    for seg in segs:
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


LATER_TOKEN = re.compile(r"[^\s()`'\"$;&|<>{}]+")  # a shell word, cut at quotes, substitution and operator characters
LATER_SUBSTITUTIONS = ("$(", "`", "<(", ">(", "<<")  # text that runs a command from inside an argument, or feeds a here-string or heredoc into one
LATER_QUOTED = re.compile(r'''\\.|'[^']*'|"(?:\\.|[^"\\])*"''')  # an escaped character or a quoted span
LATER_REFLOG = re.compile(r"@\{\d+\}")  # a git reflog selector (HEAD@{1}): no brace expansion


def _git_sub(words):
    """-> the git subcommand of WORDS (`git ...`), past the global options LATER_GIT_DIR_OPT (with its path) and LATER_GIT_FLAG_OPTS; "" when none. `git -c` is not skipped: it stays the subcommand, so it is denied."""
    at = 1
    while at < len(words):
        if words[at] == LATER_GIT_DIR_OPT:
            at += 2
        elif words[at] in LATER_GIT_FLAG_OPTS:
            at += 1
        else:
            break
    return words[at] if at < len(words) else ""


def _sed_call(words):
    """-> True when WORDS (`sed ...`, quotes already removed by shlex) is a `sed -n` call: a quiet flag among its options."""
    return bool(words) and os.path.basename(words[0]) == "sed" and any(_quiet_flag(w) for w in words[1:])


def _sed_is_print(words):
    """-> True when WORDS (`sed ...`) is a `sed -n` call whose scripts are print commands only (SED_PRINT_SCRIPT): it reads its files and changes none.
    Any other sed call gives False."""
    if not _sed_call(words):
        return False
    scripts = _sed_scripts(words[1:])
    return scripts is not None and all(
        re.fullmatch(SED_PRINT_SCRIPT, s) for s in scripts
    )  # print commands only, joined by ; or newline; any other command denies


def _runs_program(key, words):
    """-> True when WORDS, a call of KEY (a command name, or `git SUB`), holds an option that makes it run a program or rewrite files: a long option with a LATER_RUN_OPTS prefix, a short cluster holding a LATER_RUN_SHORT letter, or a LATER_RUN_SUBS subcommand."""
    longs, shorts = LATER_RUN_OPTS.get(key, ()), LATER_RUN_SHORT.get(key, "")
    if any(w in LATER_RUN_SUBS.get(key, ()) for w in words[1:]):  # any position: global options may come before the subcommand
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

    return BENIGN_REDIRECT.sub(" ", LATER_REFLOG.sub("_", LATER_QUOTED.sub(blank, seg)))


def _writes_output(words, bare):
    """-> True when BARE (`_shell_text`) holds an output redirect (LATER_WRITE_MARKS) or WORDS an option naming an output file (LATER_WRITE_OPTS, `--output=FILE` too)."""
    return any(mark in bare for mark in LATER_WRITE_MARKS) or any(w.split("=")[0] in LATER_WRITE_OPTS for w in words)


def _command_is_data(words, bare):
    """-> True when WORDS (at least a command word and a second word, wrappers removed) is an agent's own cs-later call or a reader call
    that runs no program, writes no output (LATER_WRITE_MARKS, LATER_WRITE_OPTS) and leaves no LATER_EXPANSIONS character in BARE (`_shell_text`),
    nor a LATER_GLOB_CHARS one unless it is a LATER_GLOB_READERS command. Any other command gives False."""
    name, sub = os.path.basename(words[0]), words[1]
    if name == LATER_WRAPPER:
        return sub in LATER_AGENT_SUBCOMMANDS
    marks = LATER_EXPANSIONS if name in LATER_GLOB_READERS else LATER_EXPANSIONS + LATER_GLOB_CHARS
    if any(mark in bare for mark in marks):
        return False
    if _writes_output(words, bare):
        return False
    if name == "git":
        git_sub = _git_sub(words)
        return git_sub in LATER_GIT_READERS and not _runs_program(f"git {git_sub}", words)
    if name == "sed":
        return _sed_is_print(words)
    if name == "find":
        return not any(w in LATER_FIND_RUN for w in words)
    return name in LATER_READERS and not _runs_program(name, words)


def _words_are_data(seg):
    """-> True when the later.md tool names in SEG are only arguments: SEG holds no substitution and its command is a known reader
    (LATER_READERS, `git` with a LATER_GIT_READERS subcommand, `sed -n` print-only, `find` without a LATER_FIND_RUN option; none of them runs a program
    through a LATER_RUN_OPTS or LATER_RUN_SHORT option, and the shell rewrites nothing that matters, see `_command_is_data`) or an agent's own cs-later call,
    each optionally behind `snip`, `snip run [--]` or `cs-qrun --`. The words come from shlex, so quotes and escapes resolve as the shell resolves them; unbalanced quotes give False."""
    if any(mark in seg for mark in LATER_SUBSTITUTIONS):
        return False
    try:
        words = _unwrap_wrappers(shlex.split(seg))
    except ValueError:  # unbalanced quotes: the segment is judged as a command
        return False
    return len(words) >= 2 and _command_is_data(words, _shell_text(seg))


def _foreign_script(word, segs):
    """-> True when WORD is a path to an existing file of another project that only shares the script name: it has a folder part, that folder does not
    hold this module, and no segment of SEGS changes the folder a relative WORD is read from."""
    if not os.path.dirname(word) or not os.path.isfile(word):
        return False
    if not os.path.isabs(word) and any(seg.lstrip("({ ").split()[:1] in (["cd"], ["pushd"]) for seg in segs):
        return False
    return not os.path.isfile(os.path.join(os.path.dirname(os.path.realpath(word)), os.path.basename(__file__)))


def _later_words(segs):
    """-> (basename, text after the word) for every word of SEGS naming cs-later, its script or the loop script, unless the segment only reads them (`_words_are_data`). Fails closed: an unknown command counts as running them."""
    names = (LATER_WRAPPER, LATER_SCRIPT, LATER_LOOP_SCRIPT)
    for seg in segs:
        if _words_are_data(seg):
            continue
        for m in LATER_TOKEN.finditer(seg):
            word = m.group(0).rsplit("=", 1)[-1].lstrip("!")  # `NAME=cs-later` env or git -c value, `!cs-later` git alias
            name = os.path.basename(word)
            whole = m.start() == 0 or seg[m.start() - 1].isspace()  # not the tail of `$DIR/...`
            if name in names and not (name != LATER_WRAPPER and whole and _foreign_script(word, segs)):
                yield name, seg[m.end() :]


def later_why(segs):
    """-> deny reason for an agent's cs-later call (LATER_WRAPPER or LATER_SCRIPT) whose subcommand is not in LATER_AGENT_SUBCOMMANDS, or for any call of the unattended loop script (LATER_LOOP_SCRIPT); else ''. Every such word counts wherever it stands, except in a reading command (`_later_words`). cmd_guard runs it for agent sessions only."""
    allowed = ", ".join(LATER_AGENT_SUBCOMMANDS)
    found = list(_later_words(segs))
    if any(name == LATER_LOOP_SCRIPT for name, _ in found):
        return (
            "The later.md loop runs only from its timer, never from an agent session. Leave the loop alone and file the entry with `" + LATER_WRAPPER + " add`."
        )
    for _, rest in found:
        sub = re.split(r"[\s\"'`)]", rest.lstrip(" \t\"'`"), maxsplit=1)[0]  # the word after the name: quotes, backticks and `)` cut off
        if sub not in LATER_AGENT_SUBCOMMANDS:
            return (
                f"An agent may run only {allowed} of cs-later: `{LATER_WRAPPER} add ...` files a later.md entry, `{LATER_WRAPPER} list` shows the open ones. "
                "Other subcommands belong to the lead. A search or read that names these files passes only without `$`, a redirect to a file, "
                "a run or output option, or an unquoted glob outside " + ", ".join(LATER_GLOB_READERS) + "."
            )
    return ""
