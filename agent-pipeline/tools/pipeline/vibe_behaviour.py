"""vibe_behaviour: the rules of a Vibe bash call that are not about where it reads or writes.

They hold with and without the sandbox (vibe_sandbox): commits through wt.py, no push, no git settings that change what git runs, test runs through cs-qrun.
Inside the sandbox they are the only bash rules: the mounts bound every read and write, so pipes, `;`, redirects, globs, `-r` and `find` pass.
"""

from .configuration.vibe_sandbox import SANDBOX_FIND_RUNS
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


def _argv_reason(argv) -> str:
    """-> '' when the command ARGV keeps the rules, else the deny text. A shell `-c` body and the commands of a `find` are checked as commands of their own."""
    body = shell_c_body(argv)
    why = behaviour_reason(body) if body is not None else ""
    return why or git_reason(argv) or runner_reason(argv) or next(filter(None, map(_argv_reason, _find_commands(argv))), "")


def behaviour_reason(cmd) -> str:
    """-> '' when the bash command CMD keeps the behaviour rules, else the deny text of the first one it breaks."""
    why = command_words_reason(cmd) or env_config_reason(cmd, is_git_call(cmd))
    if why:
        return why
    for seg in segments_of(cmd):
        if why := _argv_reason(xargs_argv(seg) or argv_of(seg)):
            return why
    return next(filter(None, map(behaviour_reason, substitution_bodies(cmd))), "")
