"""cmd_guard rules: the sed and servectl rules that cmd_guard.py used to hold, with the ASSIGN_WORDS constant and the parse helper they call,
moved unchanged. cmd_guard.py imports every name defined here, so the hook entry and its tests keep their imports. This module never imports cmd_guard.
"""

import os
import re
import shlex

from pipeline.configuration import SED_PRINT_SCRIPT, SERVE_SCRIPT, SERVE_SUBCOMMANDS, SERVE_WRAPPER
from pipeline.qrun_chain import strip_prefix
from pipeline.serve_rule import start_refusal

ASSIGN_WORDS = {"export", "declare", "typeset", "local", "readonly"}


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
