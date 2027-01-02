"""What a command starts: the command behind cs-qrun, snip, `uv run` and xargs, and the text a shell or python runs. Shared by the command guards, which judge
a wrapped command by the rules of the command itself. nice, env, timeout and the like are dropped by qrun_chain.strip_prefix."""

import os
import re
import shlex
from collections.abc import Iterator, Sequence
from typing import NamedTuple

from .configuration import BACKLOG_INTERPRETER_VALUE_OPTS, SNIP_WRAPPER
from .configuration.wrappers import (
    EVAL_WORD,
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
from .qrun_chain import drop_controls, is_qrun, strip_prefix
from .shellwords import WORD_RE, unquoted_text

PYTHON_WORD = re.compile(r"python[\d.]*")
CODE_CLUSTER = re.compile(r"-[A-Za-z]*c")  # `-c`, `-lc`, `-Ic`: the next word is the code
SCRIPT_ARGUMENT = re.compile(r"\$(?:[@*\d]|\{[@*\d])")  # a shell text that runs or passes on its own arguments
XARGS = "xargs"


class Started(NamedTuple):
    """The command WORDS that a runner starts, in FOLDER ("": where the runner stands); LOG: the file the runner writes."""

    words: list[str]
    folder: str = ""
    log: str = ""


def _options(words: Sequence[str], value_opts: Sequence[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """-> ((option, value) pairs, the words after them) of the leading options of WORDS; VALUE_OPTS take the next word. A `--` ends them and is dropped."""
    pairs, rest = [], list(words)
    while rest and rest[0].startswith("-") and rest[0] != "--":
        name, eq, value = rest.pop(0).partition("=")
        if not eq and name in value_opts and rest:
            value = rest.pop(0)
        pairs.append((name, value))
    return pairs, rest[1:] if rest[:1] == ["--"] else rest


def _qrun_started(words: Sequence[str]) -> Started:
    at = next(i for i, w in enumerate(words) if is_qrun(" ".join(words[: i + 1]))) + 1
    short = [opt[:n] for opt in QRUN_VALUE_OPTS for n in range(len("--x"), len(opt) + 1)]  # argparse takes `--lo` for `--log`
    pairs, command = _options(words[at:], short)
    found = {opt: value for name, value in pairs for opt in QRUN_VALUE_OPTS if opt.startswith(name)}
    return Started(command, found.get("--cwd", ""), found.get("--log", ""))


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


def run_texts(words: Sequence[str]) -> list[str]:
    """-> the command lines the call WORDS runs from a text among its arguments: `sh -c TEXT`, `eval TEXT`, and the commands a `python -c TEXT` starts."""
    if not words:
        return []
    name = os.path.basename(words[0])
    if name == EVAL_WORD:
        return [" ".join(words[1:])]
    if name in SHELL_WORDS:
        return _shell_texts(words)
    return _python_texts(words) if PYTHON_WORD.fullmatch(name) else []


def layers(words: Sequence[str]) -> Iterator[list[str]]:
    """-> WORDS from the command word on, then the command each runner in them starts: `nice cs-qrun -- timeout 5 git log` gives the run and `git log`."""
    call = strip_prefix(list(words))[0]
    while call:
        yield call
        inner = started(call)
        call = strip_prefix(list(inner.words))[0] if inner else []


def bare_command(segment: str) -> str:
    """-> SEGMENT without the brackets and shell words around its command: `then (git log)` gives `git log`."""
    text = drop_controls(segment).rstrip()
    mask = unquoted_text(text)
    while mask.endswith(")") and mask.count(")") > mask.count("("):
        text, mask = text[:-1].rstrip(), mask[:-1].rstrip()
    return text


def segment_layers(segment: str) -> list[list[str]]:
    """-> the layers of one command SEGMENT as text; [] when its quotes do not close."""
    try:
        return list(layers(shlex.split(bare_command(segment))))
    except ValueError:
        return []


def run_head(head: str) -> str:
    """-> the command text HEAD from its qrun call on when snip or `uv run` starts that call; HEAD itself otherwise."""
    return next((text for call in layers(head.split()) if is_qrun(text := " ".join(call))), head)


def source_text(segment: str, words: Sequence[str]) -> str:
    """-> WORDS, the last words of SEGMENT, as they stand there with their quotes; quoted anew when they are not its last words."""
    raw = WORD_RE.findall(segment)[-len(words) :] if words else []
    try:
        same = [shlex.split(w) for w in raw] == [[w] for w in words]
    except ValueError:
        same = False
    return " ".join(raw) if same else shlex.join(words)
