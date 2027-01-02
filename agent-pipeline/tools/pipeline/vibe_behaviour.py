"""vibe_behaviour: the rules of a Vibe bash call that are not about where it reads or writes.

They hold with and without the sandbox (agent_sandbox): commits through wt.py, no push, no git settings that change what git runs, test runs through cs-qrun.
Inside the sandbox they are the only bash rules: the mounts bound every read and write, so pipes, `;`, redirects, globs, `-r` and `find` pass.
"""

import shlex

from .command_wrap import is_python, run_texts, started
from .configuration.vibe_guard import SANDBOX_FIND_RUNS
from .qrun_chain import is_qrun
from .shellwords import segments_of, substitution_bodies
from .vibe_brace import command_word_reason, shell_commands
from .vibe_cd import xargs_argv
from .vibe_confine_rules import runner_reason
from .vibe_git import argv_of, env_config_reason, git_reason, is_git_call, shell_c_body


def command_words_reason(cmd) -> str:
    """-> '' when no command of CMD has a `$` in its command word, else the deny text.
    Each command is cut at its separators as a whole (not per segment), so a substitution in quotes stays one word."""
    for text, _ in shell_commands(cmd):
        for argv in (xargs_argv(text, keep_path=True), argv_of(text, keep_path=True)):
            why = command_word_reason(argv, cmd)
            if why:
                return why
    return ""


def _find_commands(argv) -> list[list[str]]:
    """-> the commands a `find` call ARGV runs on what it finds: the words after each SANDBOX_FIND_RUNS action."""
    if argv[:1] != ["find"]:
        return []
    return [argv[i + 1 :] for i, word in enumerate(argv) if word in SANDBOX_FIND_RUNS]


PROOF_ASK = (
    " This command stands in a python `-c` text. For a proof in a repository of its own, write the code to a script file in the scratch folder named "
    "in your brief and run it with `python3 -I <path>`."
)


def python_text_reason(argv) -> str:
    """-> '' when the commands that the python `-c` text of ARGV starts keep the behaviour rules, else the deny text. Only the literals of the text are
    known, so the path rules do not judge them."""
    why = next(filter(None, (behaviour_reason(text, True) for text in run_texts(argv))), "") if is_python(argv) else ""
    return f"{why}{PROOF_ASK}" if why else ""


def _argv_reason(argv, wrapped=False) -> str:
    """-> '' when the command ARGV keeps the rules, else the deny text. A shell `-c` body, the commands of a `find` or of a python text and the command that
    cs-qrun, snip or `uv run` starts are checked as commands of their own. WRAPPED: cs-qrun runs it, so a test run may stand bare."""
    body, inner = shell_c_body(argv), started(argv)
    why = behaviour_reason(body, wrapped) if body is not None else ""
    why = why or git_reason(argv) or ("" if wrapped else runner_reason(argv))
    if why:
        return why
    if inner:
        return _argv_reason(argv_of(shlex.join(inner.words)), wrapped or is_qrun(" ".join(argv)))
    return python_text_reason(argv) or next(filter(None, (_argv_reason(found, wrapped) for found in _find_commands(argv))), "")


def behaviour_reason(cmd, wrapped=False) -> str:
    """-> '' when the bash command CMD keeps the behaviour rules, else the deny text of the first one it breaks. WRAPPED: cs-qrun runs CMD,
    so a test run may stand bare and a `$` in a command word passes, as projects set up a test run with `eval "$(...)"`."""
    why = ("" if wrapped else command_words_reason(cmd)) or env_config_reason(cmd, is_git_call(cmd))
    if why:
        return why
    for seg in segments_of(cmd):
        if why := _argv_reason(xargs_argv(seg) or argv_of(seg), wrapped):
            return why
    return next(filter(None, (behaviour_reason(body, wrapped) for body in substitution_bodies(cmd))), "")
