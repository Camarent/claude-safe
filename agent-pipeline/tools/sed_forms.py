"""Which `sed -n` calls only print lines (the sed rule of cmd_guard and its readers of tool files)."""

import os
import re

from pipeline.configuration import SED_PRINT_SCRIPT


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


def sed_call(words):
    """-> True when WORDS (`sed ...`, quotes already removed by shlex) is a `sed -n` call: a quiet flag among its options."""
    return bool(words) and os.path.basename(words[0]) == "sed" and any(_quiet_flag(w) for w in words[1:])


def sed_is_print(words, allowed=SED_PRINT_SCRIPT):
    """-> True when WORDS (`sed ...`) is a `sed -n` call whose scripts are print commands only (the pattern ALLOWED): it reads its files and changes none.
    Any other sed call gives False."""
    if not sed_call(words):
        return False
    scripts = _sed_scripts(words[1:])
    return scripts is not None and all(re.fullmatch(allowed, s) for s in scripts)  # print commands only, joined by ; or newline; any other command denies
