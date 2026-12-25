"""vibe_git: the git and shell-word rules of a Mistral Vibe job session.

- git_reason(argv): the deny text for a git push, commit, alias config or git env config, '' to allow.
- segments_of, _split_words, argv_of and shell_c_body split a shell command into the words the shell runs; vibe_confine uses them too.
"""

import os
import re
import shlex

from .configuration import tool_cmd
from .vibe_deny import _retryable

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
GIT_ALIAS_PREFIX = "alias."  # an alias can hide a push or commit behind any other subcommand name
GIT_ALIAS_DENY = _retryable(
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

SEGMENT_SPLIT_RE = re.compile(
    r"&&|;|(?<![<>])&(?!>)|\n|[(){}`]"
)  # a `&` that follows `<` or `>` (`2>&1`, `>&2`) or precedes `>` (`&>o`) is a redirect, not a background cut; subshell, group and backtick bodies split too: a git or test call inside them is its own segment; a pipe or `||` is found by _scan_unquoted, not here (a quoted `a||b` stays one segment)
COMMENT_WORD_BREAK = " \t\n;&|("  # the characters that let a following unquoted `#` start a shell comment
CASE_WORD_RE = re.compile(r"\bcase\b")
BACKTICK_ESCAPE_RE = re.compile(r"\\([\\`$])")  # the backslash the shell removes inside a backtick body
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


def _quote_step(cmd, i, quote) -> tuple[int, str | None]:
    """-> (next index, next quote state) for the character at I of CMD inside a quote run QUOTE: a backslash skips the next character except in single quotes; the closing quote (`'` for an ANSI-C `$'...'` run) ends the run."""
    c = cmd[i]
    if quote == "'":
        return i + 1, (None if c == "'" else quote)
    if c == "\\":
        return i + 2, quote
    closer = "'" if quote == "$" else quote
    return i + 1, (None if c == closer else quote)


def _double_quote_step(cmd, i, stack: list[tuple[str | None, str]]) -> tuple[int, str | None]:
    """-> (next index, next quote state) for the character at I of CMD inside a double quote: a backslash skips the next character, `\"` closes the quote, and a `$(...)` or backtick opens a command body, so the body is unquoted (STACK holds the quote to restore at the body's close)."""
    c = cmd[i]
    nxt = cmd[i + 1 : i + 2]
    if c == "\\":
        return i + 2, '"'
    if c == '"':
        return i + 1, None
    if c == "$" and nxt == "(":
        stack.append(('"', ")"))
        return i + 2, None
    if c == "`":
        stack.append(('"', "`"))
        return i + 1, None
    return i + 1, '"'


def _unquoted_step(cmd, i, stack: list[tuple[str | None, str]]) -> tuple[int, str | None, tuple[int, int] | None]:
    """-> (next index, next quote state, cut span or None) for the character at I of CMD outside quotes: a backslash escapes the next character, `$'` opens an ANSI-C run, `'`/`\"` open a quote, `(` opens a body, a `)` or backtick that closes an open body restores its quote; a `|` is a pipe cut of 1 char and a `||` a cut of 2 chars."""
    c = cmd[i]
    nxt = cmd[i + 1 : i + 2]
    if c == "\\":
        return i + 2, None, None
    if c == "$" and nxt == "'":
        return i + 2, "$", None
    if c in "'\"":
        return i + 1, c, None
    if c == "(":
        stack.append((None, ")"))
        return i + 1, None, None
    if c == ")" and stack and stack[-1][1] == ")":
        return i + 1, stack.pop()[0], None
    if c == "`":
        if stack and stack[-1][1] == "`":
            return i + 1, stack.pop()[0], None
        stack.append((None, "`"))
        return i + 1, None, None
    if c == "|" and nxt == "|":
        return i + 2, None, (i, i + 2)
    if c == "|":
        return i + 1, None, (i, i + 1)
    return i + 1, None, None


def _escaped(cmd, i) -> bool:
    """-> True when the character at I of CMD is escaped: an odd run of backslashes right before it."""
    k = i
    while k > 0 and cmd[k - 1] == "\\":
        k -= 1
    return (i - k) % 2 == 1


def _comment_start(cmd, i) -> bool:
    """-> True when the `#` at I of CMD, outside quotes, starts a comment: it opens a word, so the character before it is a word break (space, tab, newline, `;`, `&`, `|`, `(`) that is not escaped."""
    return cmd[i] == "#" and (i == 0 or (cmd[i - 1] in COMMENT_WORD_BREAK and not _escaped(cmd, i - 1)))


def _step(cmd, i, quote, stack: list[tuple[str | None, str]]) -> tuple[int, str | None, tuple[int, int] | None, bool]:
    """-> (next index, next quote state, pipe cut or None, kept) for the step at I of CMD: KEPT is False for a quoted, escaped or comment character, which a metacharacter test must not see. A comment runs to the next newline, which is left for the caller."""
    if quote == '"':
        j, q = _double_quote_step(cmd, i, stack)
        return j, q, None, False
    if quote:  # single quotes or an ANSI-C `$'...'` run: literal, closed by its quote
        j, q = _quote_step(cmd, i, quote)
        return j, q, None, False
    if _comment_start(cmd, i):
        end = cmd.find("\n", i)
        return (len(cmd) if end < 0 else end), None, None, False
    j, q, cut = _unquoted_step(cmd, i, stack)
    return j, q, cut, cmd[i] != "\\"


def _scan_unquoted(cmd) -> tuple[list[tuple[int, int]], str]:
    """-> (the span of each pipe of CMD outside quotes, MASK). A pipe is each `|` outside single quotes, double quotes, ANSI-C `$'...'` runs and comments, and each `||` outside them; a backslash escapes the next character outside single quotes, so `\\"` is not a quote. A `$(...)` or backtick inside double quotes runs a command, so its body is unquoted: a pipe there is a pipe. MASK is CMD with every quoted, escaped or comment character replaced by `_`. One linear scan; STACK holds the quote state to restore at the close of each open `(`, `$(` or backtick body."""
    pipes, mask = [], []
    quote = None  # None: unquoted; "'" single quotes; '"' double quotes; "$" an ANSI-C `$'...'` run
    stack: list[tuple[str | None, str]] = []  # (quote to restore, closer `)` or backtick) for each open body
    i, n = 0, len(cmd)
    while i < n:
        j, quote, cut, kept = _step(cmd, i, quote, stack)
        if cut is not None:
            pipes.append(cut)
        mask.append(cmd[i:j] if kept else "_" * (j - i))
        i = j
    return pipes, "".join(mask)


def unquoted_text(cmd) -> str:
    """-> CMD with every character outside quotes, comments and escapes kept and every other character `_`: a metacharacter test reads this, so a quoted `|`, `(` or `&` is not one."""
    return _scan_unquoted(cmd)[1]


def substitution_bodies(cmd) -> list[str]:
    """-> the body of each outermost `$(...)` and backtick substitution of CMD, inside double quotes too; single quotes, comments and escapes make it text. A backtick body loses one level of backslashes, as the shell removes it. An unclosed body runs to the end of CMD, and so does one with the word `case`, whose pattern `)` does not close it."""
    bodies: list[str] = []
    quote = None
    stack: list[tuple[str | None, str]] = []
    opened: list[tuple[int, bool]] = []  # per open STACK entry: (body start, True for a substitution)
    i = 0
    while i < len(cmd):
        j, quote, _, _ = _step(cmd, i, quote, stack)
        if len(stack) > len(opened):
            opened.append((j, stack[-1][1] == "`" or cmd[i:j] == "$(" or (i > 0 and cmd[i - 1] == "$" and not _escaped(cmd, i - 1))))
        elif len(stack) < len(opened):
            start, substitution = opened.pop()
            if substitution and not any(outer for _, outer in opened):
                bodies.append(_body(cmd, start, i, cmd[i]))
        i = j
    unclosed = next((n for n, (_, substitution) in enumerate(opened) if substitution), None)
    if unclosed is not None:
        bodies.append(_body(cmd, opened[unclosed][0], len(cmd), stack[unclosed][1]))
    return bodies


def _body(cmd, start, end, closer) -> str:
    """-> the command of the substitution body of CMD from START to its CLOSER at END (see substitution_bodies)."""
    body = cmd[start:end]
    if CASE_WORD_RE.search(body):
        body = cmd[start:]
    return BACKTICK_ESCAPE_RE.sub(r"\1", body) if closer == "`" else body


def split_with_separators(cmd) -> list[str]:
    """-> CMD cut at every chain operator and every pipe outside quotes, as [text, operator, text, ...] (like re.split with a group; texts may be empty). The operators are found in the unquoted mask, so a quoted `(`, `;` or `&&` is text."""
    pipes, mask = _scan_unquoted(cmd)
    cuts = [m.span() for m in SEGMENT_SPLIT_RE.finditer(mask)] + pipes
    parts, pos = [], 0
    for start, end in sorted(cuts):
        parts += [cmd[pos:start], cmd[start:end]]
        pos = end
    parts.append(cmd[pos:])
    return parts


def segments_of(cmd) -> list[str]:
    """-> the command split at chain operators and at each pipe outside quotes, each stripped."""
    return [s.strip() for s in split_with_separators(cmd)[::2] if s.strip()]


def _split_words(seg) -> list[str]:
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
    argv = _split_words(seg)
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
    return sub_write or len(positional) >= 2 or any(a in GIT_CONFIG_WRITE_OPTS for a in args)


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
    for word in _split_words(cmd):
        if ENV_ASSIGN_RE.match(word) and GIT_ENV_CONFIG_RE.match(word.split("=", 1)[0]):
            return _retryable(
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
        elif word.startswith("-c") and not word.startswith("--") and len(word) > 2:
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
        return _retryable(
            "git push is not allowed in a job: the driver publishes. Remove the push.",
            "`git status`, a read-only git call.",
        )
    if sub == "commit":
        return _retryable(
            f"git commit is not allowed except through `wt.py commit`. Use `{tool_cmd('wt.py')} commit`.",
            f'`{tool_cmd("wt.py")} commit --stage S --task T --subject "feat(area): what"`.',
        )
    return ""
