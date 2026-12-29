"""vibe_git: the git and shell-word rules of a Mistral Vibe job session.

- git_reason(argv): the deny text for a git push, commit, alias config or git env config, '' to allow.
- split_words, argv_of and shell_c_body split a shell command into the words the shell runs; segments_of (shellwords) cuts it into segments; vibe_confine uses them too.
"""

import os
import re
import shlex

from .configuration import GIT_ALIAS_VALUE_WORDS, tool_cmd
from .shellwords import segments_of
from .vibe_deny import retryable

GIT_VALUE_OPTS = (
    "-C",
    "-c",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--super-prefix",
    "--config-env",
)  # global git options that take the next token as value
GIT_CONFIG_OPTS = ("-c", "--config-env")  # global git options whose value is `NAME=...`: NAME is a config key
GIT_C_OPT = "-c"  # the short global git option `-c NAME=VALUE`, attached (-cNAME=VALUE) or separate
GIT_ALIAS_PREFIX = "alias."  # an alias can hide a push or commit behind any other subcommand name
GIT_ALIAS_DENY = retryable(
    "git -c alias.* is not allowed in a job: an alias can hide a push or commit. Remove the alias config.",
    "`git status`, a git call without an alias config.",
)
GIT_ENV_CONFIG_RE = re.compile(r"^GIT_CONFIG_(COUNT|PARAMETERS|KEY_\d+|VALUE_\d+)$")  # env vars that git reads as config pairs, the env form of `-c`
GIT_CONFIG_READ_OPTS = ("--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l")  # `git config` reads: no write
GIT_CONFIG_WRITE_OPTS = ("--unset", "--unset-all", "--add", "--replace-all", "--rename-section", "--remove-section")
GIT_CONFIG_READ_SUBS = ("get", "get-all", "get-regexp", "get-urlmatch", "list")  # `git config <subcommand>` forms that only read
GIT_CONFIG_WRITE_SUBS = ("set", "add", "unset", "unset-all", "replace-all", "rename-section", "remove-section")  # `git config <subcommand>` forms that write
GIT_CONFIG_FILE_OPTS = ("-f", "--file", "--blob")  # `git config` options that take the next word as value
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_]\w*=")
ASSIGN_WORD_RE = re.compile(r"^[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=")  # a leading assignment word: `name=`, `name+=`, `name[i]=`
REDIRECT_WORD_RE = re.compile(
    r"^(?:\d*|&)[<>]"
)  # a leading redirect word: `>o`, `2>/dev/null`, `<docs`, `&>o`; its target is the next word when the operator stands alone
REDIRECT_OP_ALONE_RE = re.compile(r"^(?:\d*|&)(?:[<>]{1,2}&?|[<>]\|)$")  # a redirect operator with its target in the next word: `>`, `2>`, `>>`, `>&`, `&>`
CASE_PATTERN_RE = re.compile(r"^[^$(`]*\)$")  # a case arm pattern: `a)`, `*)`, `a|b)`; a `$(` substitution is not one
GROUP_OPENERS = ("{", "(")  # a brace group or subshell opener: argv_of drops it, the command word follows it (`{ $x f; }`, `( $x f )`)

SHELL_WORDS = ("bash", "sh", "zsh", "dash")  # shells whose `-c` string is a command line of its own
EVAL_WORD = "eval"  # the shell builtin whose words form a command line of their own
SHELL_C_RE = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")  # `-c`, `-lc`, `-ec`
WRAPPER_WORDS = (
    "env",
    "command",
    "exec",
    "nohup",
    "timeout",
    "nice",
    "ionice",
    "stdbuf",
    "xargs",
    "sudo",
    "time",
)  # words that run the next word as the command
SHELL_KEYWORDS = (
    "if",
    "then",
    "do",
    "else",
    "elif",
    "while",
    "until",
    "!",
    "coproc",
)  # shell reserved words that run the next word; `time` is a wrapper word instead (its -p option is skipped)
WRAPPER_POSITIONAL = {"timeout": 1}  # wrapper words that take N positional words before the command (timeout DURATION)
WRAPPER_VALUE_OPTS = {  # per wrapper: the options that take the next token as their value
    "env": ("-u", "--unset", "-C", "--chdir"),
    "exec": ("-a",),
    "timeout": ("-s", "--signal", "-k", "--kill-after"),
    "nice": ("-n", "--adjustment"),
    "ionice": ("-c", "-n", "-p", "-P", "-u"),
    "stdbuf": ("-i", "-o", "-e"),
    "xargs": ("-a", "-d", "-E", "-I", "-L", "-n", "-P", "-s"),
    "sudo": ("-u", "-g", "-C", "-h", "-p", "-r", "-U"),
    "time": ("-f", "-o"),
}
ENV_SPLIT_OPTS = ("-S", "--split-string")  # `env -S 'cmd args'`: the value is a command line of its own
ENV_SPLIT_PREFIXES = ("-S", "--split-string=")  # the same option with the value attached


def split_words(seg) -> list[str]:
    """-> the shell words of SEG, raw: VAR=value words and wrapper words are kept (quotes removed)."""
    try:
        return shlex.split(seg)
    except ValueError:
        return re.findall(r"[^\s\"']+", seg)


def _after_shell_word(argv):
    """-> ARGV without the shell word it starts with (an assignment, a shell keyword, a group opener, a case arm pattern, a redirect with its target, or a `case WORD in` header), None when it starts with none of them."""
    raw = argv[0]
    if ASSIGN_WORD_RE.match(raw) or raw in SHELL_KEYWORDS or raw in GROUP_OPENERS or CASE_PATTERN_RE.match(raw):
        return argv[1:]
    if REDIRECT_WORD_RE.match(raw):
        return argv[2:] if REDIRECT_OP_ALONE_RE.match(raw) else argv[1:]
    if raw == "case" and "in" in argv[1:]:
        return argv[argv.index("in", 1) + 1 :]
    return None


def argv_of(seg, keep_path=False) -> list[str]:
    """-> the words of SEG as the shell runs them: VAR=value words, shell keywords (SHELL_KEYWORDS), redirects with their targets, group openers, case arm patterns, wrapper words (WRAPPER_WORDS) with their options and positional words dropped, and the command line of `env -S`; argv[0] is reduced to its basename so `/usr/bin/git` and `./git` match the same rules as `git`; KEEP_PATH leaves argv[0] as written."""
    argv = split_words(seg)
    owner, pending = "", 0  # owner: the wrapper word the loop is inside; pending: its positional words still to skip
    while argv:
        raw = argv[0]
        head = os.path.basename(raw)
        rest = _after_shell_word(argv)
        if rest is not None:
            argv = rest
        elif head in WRAPPER_WORDS:
            owner, pending = head, WRAPPER_POSITIONAL.get(head, 0)
            argv = argv[1:]
        elif owner == "env" and (raw in ENV_SPLIT_OPTS or raw.startswith(ENV_SPLIT_PREFIXES)):
            return _env_split(raw, argv, keep_path)
        elif owner and raw.startswith("-"):
            argv = argv[2:] if raw in WRAPPER_VALUE_OPTS.get(owner, ()) else argv[1:]
        elif owner and pending:
            pending -= 1
            argv = argv[1:]
        else:
            break
    if argv and not keep_path:
        argv = [os.path.basename(argv[0]), *argv[1:]]
    return argv


def _env_split(raw, argv, keep_path=False) -> list[str]:
    """-> the words of an `env -S` call: the split string (a command line of its own) then the words after it. RAW is argv[0] of ARGV."""
    if raw in ENV_SPLIT_OPTS:  # the value is the next word
        return argv_of(argv[1] if len(argv) > 1 else "", keep_path) + argv[2:]
    text = raw.split("=", 1)[1] if raw.startswith("--split-string=") else raw[2:]  # the value is attached to the option
    return argv_of(text, keep_path) + argv[1:]


def shell_c_body(argv):
    """-> the command string of a shell `-c` call in ARGV (every word after the `-c`), None when ARGV is not one."""
    if argv and argv[0] == EVAL_WORD:  # `eval 'git ...'`: the words after eval are a command line of their own
        return " ".join(argv[1:]) if len(argv) > 1 else None
    if not argv or argv[0] not in SHELL_WORDS:
        return None
    for i in range(1, len(argv)):
        if SHELL_C_RE.match(argv[i]):
            return " ".join(argv[i + 1 :])
        if not argv[i].startswith("-"):
            break
    return None


def _git_sub_index(argv) -> int:
    """-> the index in ARGV of the git subcommand (global options skipped, value options consume their value), -1 when ARGV is not a git call or has none."""
    if not argv or argv[0] != "git":
        return -1
    i = 1
    while i < len(argv):
        if argv[i] in GIT_VALUE_OPTS:
            i += 2
        elif argv[i].startswith("-"):
            i += 1
        else:
            return i
    return -1


def _git_subcommand(argv) -> str:
    """-> the git subcommand of ARGV, '' when ARGV is not a git call."""
    i = _git_sub_index(argv)
    return argv[i] if i >= 0 else ""


def _config_positionals(args) -> list[str]:
    """-> the positional words of the `git config` ARGS, the value of a file option (`-f FILE`) skipped with its value and the other options dropped."""
    positional, j = [], 0
    while j < len(args):
        if args[j] in GIT_CONFIG_FILE_OPTS:
            j += 2
        elif args[j].startswith("-"):
            j += 1
        else:
            positional.append(args[j])
            j += 1
    return positional


def _config_alias_write(argv) -> bool:
    """True when ARGV is a `git config` call that writes an alias.* key (a set, add, unset or replace). A read (`--get`, `--list`, or the key alone) is not a write."""
    i = _git_sub_index(argv)
    if i < 0 or argv[i] != "config":
        return False
    args = argv[i + 1 :]
    if any(a in GIT_CONFIG_READ_OPTS for a in args):
        return False
    positional = _config_positionals(args)
    if not positional or positional[0] in GIT_CONFIG_READ_SUBS:
        return False
    sub_write = positional[0] in GIT_CONFIG_WRITE_SUBS
    if sub_write:
        positional = positional[1:]
    if not positional or not positional[0].lower().startswith(GIT_ALIAS_PREFIX):
        return False
    return sub_write or len(positional) >= GIT_ALIAS_VALUE_WORDS or any(a in GIT_CONFIG_WRITE_OPTS for a in args)


def is_git_call(cmd) -> bool:
    """True when some segment of CMD is a git call: argv[0] is git, or a shell `-c` body of a segment contains one (checked recursively, so `sh -c 'git ...'` counts)."""
    for seg in segments_of(cmd):
        argv = argv_of(seg)
        if argv and argv[0] == "git":
            return True
        body = shell_c_body(argv)
        if body is not None and is_git_call(body):
            return True
    return False


def env_config_reason(cmd, git_call) -> str:
    """'' unless GIT_CALL (the command has a git call, see is_git_call) is true and a word of CMD sets a git env config name (`GIT_CONFIG_COUNT=1 git ...`, or an earlier `export GIT_CONFIG_COUNT=1` segment): git reads those as config pairs, so an alias can be set this way. Scanned on the raw words of CMD, since argv_of drops the VAR=value words."""
    if not git_call:
        return ""
    for word in split_words(cmd):
        if ENV_ASSIGN_RE.match(word) and GIT_ENV_CONFIG_RE.match(word.split("=", 1)[0]):
            return retryable(
                "git env config (GIT_CONFIG_COUNT or GIT_CONFIG_KEY_<n>) is not allowed in a job: it can set an alias that hides a push or commit. Remove the env assign.",
                "`git status`, a git call without a GIT_CONFIG_* word before it.",
            )
    return ""


def _git_config_names(argv) -> list[str]:
    """-> the config names that the global `-c NAME=VALUE` and `--config-env NAME=ENVVAR` options of git ARGV set (before the subcommand, both the separate and the attached forms)."""
    if not argv or argv[0] != "git":
        return []
    names, i = [], 1
    while i < len(argv):
        word = argv[i]
        if word in GIT_VALUE_OPTS:
            if word in GIT_CONFIG_OPTS and i + 1 < len(argv):
                names.append(argv[i + 1].split("=", 1)[0])
            i += 2
        elif word.startswith("--config-env="):
            names.append(word[len("--config-env=") :].split("=", 1)[0])
            i += 1
        elif word.startswith(GIT_C_OPT) and not word.startswith("--") and len(word) > len(GIT_C_OPT):
            names.append(word[2:].split("=", 1)[0])  # attached form `-cNAME=VALUE`
            i += 1
        elif word.startswith("-"):
            i += 1
        else:
            break
    return names


def git_reason(argv) -> str:
    """'' when ARGV is not a git push or commit or alias config; else the deny text."""
    if any(name.lower().startswith(GIT_ALIAS_PREFIX) for name in _git_config_names(argv)):
        return GIT_ALIAS_DENY
    sub = _git_subcommand(argv)
    if sub == "config" and _config_alias_write(argv):
        return GIT_ALIAS_DENY
    if sub == "push":
        return retryable(
            "git push is not allowed in a job: the driver publishes. Remove the push.",
            "`git status`, a read-only git call.",
        )
    if sub == "commit":
        return retryable(
            f"git commit is not allowed except through `wt.py commit`. Use `{tool_cmd('wt.py')} commit`.",
            f'`{tool_cmd("wt.py")} commit --stage S --task T --subject "feat(area): what"`.',
        )
    return ""
