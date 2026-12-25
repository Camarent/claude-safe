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
    LATER_GIT_READERS,
    LATER_LOOP_SCRIPT,
    LATER_READERS,
    LATER_SCRIPT,
    LATER_WRAPPER,
    SED_PRINT_SCRIPT,
    SERVE_SCRIPT,
    SERVE_SUBCOMMANDS,
    SERVE_WRAPPER,
)
from pipeline.qrun_chain import strip_prefix
from pipeline.serve_rule import start_refusal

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
    if not words or os.path.basename(words[0]) != "sed" or not any(_quiet_flag(w) for w in words[1:]):
        return False
    scripts = _sed_scripts(words[1:])
    return scripts is None or not all(
        re.fullmatch(SED_PRINT_SCRIPT, s) for s in scripts
    )  # print commands only, joined by ; or newline; any other command denies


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


def _words_are_data(seg):
    """-> True when the later.md tool names in SEG are only arguments: SEG holds no substitution and its command is a known reader
    (LATER_READERS, `git` with a LATER_GIT_READERS subcommand) or an agent's own cs-later call, each optionally behind `snip` or `snip run [--]`."""
    if any(mark in seg for mark in LATER_SUBSTITUTIONS):
        return False
    words = seg.split()
    if words[:2] == ["snip", "run"]:
        words = words[3:] if words[2:3] == ["--"] else words[2:]
    elif words[:1] == ["snip"]:
        words = words[1:]
    if len(words) < 2:
        return False
    name, sub = os.path.basename(words[0]), words[1]
    if name == "git":
        return sub in LATER_GIT_READERS
    return name in LATER_READERS or (name == LATER_WRAPPER and sub in LATER_AGENT_SUBCOMMANDS)


def _later_words(segs):
    """-> (basename, text after the word) for every word of SEGS naming cs-later, its script or the loop script, unless the segment only reads them (`_words_are_data`). Fails closed: an unknown command counts as running them."""
    names = (LATER_WRAPPER, LATER_SCRIPT, LATER_LOOP_SCRIPT)
    for seg in segs:
        if _words_are_data(seg):
            continue
        for m in LATER_TOKEN.finditer(seg):
            word = m.group(0).rsplit("=", 1)[-1].lstrip("!")  # `NAME=cs-later` env or git -c value, `!cs-later` git alias
            name = os.path.basename(word)
            if name in names:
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
                "Other subcommands belong to the lead."
            )
    return ""
