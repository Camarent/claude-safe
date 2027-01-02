"""What a command starts: the command behind cs-qrun, snip, `uv run` and xargs, and the text a shell or python runs. Shared by the command guards, which judge
a wrapped command by the rules of the command itself. nice, env, timeout and the like are dropped by qrun_chain.strip_prefix.

Known limits, forms no guard here sees through: options joined after the `c` of a shell (`bash -cx TEXT`), a text on the input of a shell (`bash <<EOF`,
`echo TEXT | sh`), `env -vS TEXT`, a name imported under another name in a `python -c` text, a word that a program computes, a script file. cmd_guard and
review_guard also do not read `$(...)`, backticks and `<(...)`; review_guard does not read a command held in a variable or an arm of `case` after the first;
cmd_guard does not read `find -exec` or a pipe behind `sh -c '...'`."""

import os
import re
import shlex
from collections.abc import Iterator, Sequence
from typing import NamedTuple

from .configuration import BACKLOG_INTERPRETER_VALUE_OPTS, SNIP_PATH, SNIP_WRAPPER
from .configuration.wrappers import (
    EVAL_WORD,
    GUARD_MAX_CHARS,
    GUARD_MAX_LAYERS,
    GUARD_MAX_PARTS,
    QRUN_VALUE_OPTS,
    SHELL_VALUE_OPTS,
    SHELL_WORDS,
    SNIP_RUN_WORDS,
    SNIP_TEXT_WORDS,
    UV_RUN_WORD,
    UV_VALUE_OPTS,
    UV_WORD,
    WRAPPER_VALUE_OPTS,
)
from .python_calls import started_commands
from .qrun_chain import drop_controls, is_qrun, option_value, strip_prefix, unquoted
from .run_place import QRUN_FOLDER_OPT, command_folders
from .shellwords import WORD_RE, join_continuations, split_commands, strip_heredocs, unquoted_text

PYTHON_WORD = re.compile(r"python[\d.]*")
CODE_CLUSTER = re.compile(r"-[A-Za-z]*c")  # `-c`, `-lc`, `-Ic`: the next word is the code
SCRIPT_ARGUMENT = re.compile(r"\$(?:[@*\d]|\{[@*\d])")  # a shell text that runs or passes on its own arguments
XARGS = "xargs"
LIMIT_ASK = "Split it: one plain command per Bash call, a long text or a loop in a script file."


class Started(NamedTuple):
    """The command WORDS that a runner starts, in FOLDER ("": where the runner stands); LOG: the file the runner writes."""

    words: list[str]
    folder: str = ""
    log: str = ""


def _options(words: Sequence[str], value_opts: Sequence[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """-> ((option, value) pairs, the words after them) of the leading options of WORDS; VALUE_OPTS take a value. A `--` ends them and is dropped."""
    pairs, at = [], 0
    while at < len(words) and words[at].startswith("-") and words[at] != "--":
        option, value, count = option_value(words[at : at + 2], value_opts)
        pairs.append((option or words[at], value))
        at += count
    return pairs, list(words[at + 1 :] if words[at : at + 1] == ["--"] else words[at:])


def run_call(words: Sequence[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """-> ((option, value) pairs of cs-qrun, the command it runs) of the qrun call WORDS. A shortened option counts as the whole one."""
    at = next(i for i, _ in enumerate(words) if is_qrun(" ".join(words[: i + 1]))) + 1
    return _options(words[at:], QRUN_VALUE_OPTS)


def named_folders(words: Sequence[str]) -> list[str]:
    """-> each folder that the qrun call WORDS names as the place of the run: with the option of qrun and with a folder option of its command."""
    pairs, command = run_call(words)
    return [*(value for name, value in pairs if name == QRUN_FOLDER_OPT), *command_folders(command)]


def _qrun_started(words: Sequence[str]) -> Started:
    pairs, command = run_call(words)
    found = dict(pairs)
    return Started(command, found.get("--cwd", ""), found.get("--log", ""))


def is_snip(word: str) -> bool:
    """-> True when the command word WORD is snip itself: its plain name or the path it is installed at, no other file of that name."""
    return word in (SNIP_WRAPPER, SNIP_PATH)


def started(words: Sequence[str]) -> Started | None:
    """-> the command that the runner call WORDS (quotes removed, strip_prefix applied) starts; None when WORDS call no runner of this module."""
    if not words:
        return None
    name = os.path.basename(words[0])
    if is_qrun(" ".join(words)):
        return _qrun_started(words)
    if name == SNIP_WRAPPER:
        _, rest = _options(words[1:], ())
        if rest[:1] and rest[0] in SNIP_TEXT_WORDS:
            return None
        return Started(_options(rest[1:], ())[1] if rest[:1] and rest[0] in SNIP_RUN_WORDS else rest)
    if name == UV_WORD:
        _, rest = _options(words[1:], UV_VALUE_OPTS)
        return Started(_options(rest[1:], UV_VALUE_OPTS)[1]) if rest[:1] == [UV_RUN_WORD] else None
    return Started(_options(words[1:], WRAPPER_VALUE_OPTS[XARGS])[1]) if name == XARGS else None


def _after_code_option(words: Sequence[str], value_opts: Sequence[str]) -> list[str] | None:
    """-> the words after the option that says the code follows (`-c`) and the options around it; None when WORDS have none before their first operand."""
    code, rest = False, list(words)
    while rest and rest[0][:1] in ("-", "+") and len(rest[0]) > 1:
        word = rest.pop(0)
        code = code or CODE_CLUSTER.fullmatch(word) is not None
        if word in value_opts and rest:
            rest.pop(0)
    return rest if code else None


def _shell_texts(words: Sequence[str]) -> list[str]:
    """-> the command line a shell call WORDS gets through `-c`, and its arguments as a command when that text uses them (`sh -c '"$@"' _ cmd`)."""
    rest = _after_code_option(words[1:], SHELL_VALUE_OPTS)
    if not rest:
        return []
    text, arguments = rest[0], rest[1:]
    if not SCRIPT_ARGUMENT.search(text):
        return [text]
    filled = SCRIPT_ARGUMENT.sub(lambda m: _argument(m.group(0), arguments), text.replace('"', "").replace("}", ""))
    return [text, filled]


def _argument(mark: str, arguments: Sequence[str]) -> str:
    """-> what the shell puts for MARK (`$1`, `${@`) from the ARGUMENTS after the `-c` text, the first of which is `$0`."""
    which = mark[-1]
    picked = arguments[int(which) : int(which) + 1] if which.isdigit() else arguments[1:]
    return shlex.join(picked)


def _python_texts(words: Sequence[str]) -> list[str]:
    """-> the command lines that the `-c` text of a python call WORDS starts."""
    for i, word in enumerate(words[1:], start=1):
        if words[i - 1] in BACKLOG_INTERPRETER_VALUE_OPTS["python"]:
            continue
        if not word.startswith("-") or word == "-m":
            break
        if CODE_CLUSTER.fullmatch(word):
            return started_commands(words[i + 1]) if i + 1 < len(words) else []
        if word.startswith("-c"):
            return started_commands(word[2:])
    return []


def is_python(words: Sequence[str]) -> bool:
    """-> True when the call WORDS starts a python interpreter."""
    return bool(words) and PYTHON_WORD.fullmatch(os.path.basename(words[0])) is not None


def run_texts(words: Sequence[str]) -> list[str]:
    """-> the command lines the call WORDS runs from a text among its arguments: `sh -c TEXT`, `eval TEXT`, and the commands a `python -c TEXT` starts."""
    if not words:
        return []
    name = os.path.basename(words[0])
    if name == EVAL_WORD:
        return [" ".join(words[1:])]
    if name in SHELL_WORDS:
        return _shell_texts(words)
    return _python_texts(words) if is_python(words) else []


def layers(words: Sequence[str]) -> Iterator[list[str]]:
    """-> WORDS from the command word on, then the command each runner in them starts: `nice cs-qrun -- timeout 5 git log` gives the run and `git log`.
    At most one more than GUARD_MAX_LAYERS: limit_why refuses such a command."""
    call = strip_prefix(list(words))[0]
    for _ in range(GUARD_MAX_LAYERS + 1):
        if not call:
            return
        yield call
        inner = started(call)
        call = strip_prefix(list(inner.words))[0] if inner else []


def bare_command(segment: str) -> str:
    """-> SEGMENT without the brackets and shell words around its command: `then (git log)` gives `git log`."""
    text = drop_controls(segment).rstrip()
    mask = unquoted_text(text)
    while _closes_more(mask):
        text, mask = text[:-1].rstrip(), mask[:-1].rstrip()
    return text


def _closes_more(mask: str) -> bool:
    """-> True when the last bracket of MASK (unquoted_text of a command) closes what was opened before the command: `a b)`, `a b) }`."""
    if mask.endswith("}"):
        return mask[:-1].rstrip().endswith(")")
    return mask.endswith(")") and mask.count(")") > mask.count("(")


def segment_layers(segment: str) -> list[list[str]]:
    """-> the layers of one command SEGMENT as text; [] when its quotes do not close."""
    try:
        return list(layers(shlex.split(bare_command(segment))))
    except ValueError:
        return []


def segments(cmd: str) -> list[str]:
    """-> the commands of the line CMD, quotes kept: cut at each separator outside quotes; a heredoc body is none."""
    return split_commands(join_continuations(strip_heredocs(cmd)))


def _too_deep(cmd: str, room: int) -> bool:
    """-> True when a command in CMD starts another one, that one the next, and so on, more than ROOM times."""
    for segment in segments(cmd):
        for depth, call in enumerate(segment_layers(segment), start=1):
            if depth > room or any(_too_deep(text, room - depth) for text in run_texts(call)):
                return True
    return False


def limit_why(cmd: str) -> str:
    """-> why a guard refuses CMD unread: too long, too many parts or commands nested too deep; "" when it is none of these. Each guard asks this first, so
    its own reading of CMD stays short."""
    if len(cmd) > GUARD_MAX_CHARS:
        return f"The command has more than {GUARD_MAX_CHARS} characters; the guard does not read it. {LIMIT_ASK}"
    if len(segments(cmd)) > GUARD_MAX_PARTS:
        return f"The command has more than {GUARD_MAX_PARTS} parts; the guard does not read it. {LIMIT_ASK}"
    if _too_deep(cmd, GUARD_MAX_LAYERS):
        return f"More than {GUARD_MAX_LAYERS} commands are nested in each other here; the guard does not read them. {LIMIT_ASK}"
    return ""


def run_head(head: str) -> str:
    """-> the command text HEAD from its qrun call on when snip or `uv run` starts that call; HEAD itself otherwise."""
    calls = layers([unquoted(w) for w in head.split()])
    return next((text for call in calls if is_qrun(text := " ".join(call))), head)


def past_snip(head: str) -> str:
    """-> the command text HEAD without a snip (is_snip) in front of it."""
    calls = list(layers([unquoted(w) for w in head.split()]))
    return " ".join(calls[1]) if len(calls) > 1 and is_snip(calls[0][0]) else head


def source_text(segment: str, words: Sequence[str]) -> str:
    """-> WORDS, the last words of SEGMENT, as they stand there with their quotes; quoted anew when they are not its last words."""
    raw = WORD_RE.findall(segment)[-len(words) :] if words else []
    try:
        same = [shlex.split(w) for w in raw] == [[w] for w in words]
    except ValueError:
        same = False
    return " ".join(raw) if same else shlex.join(words)
