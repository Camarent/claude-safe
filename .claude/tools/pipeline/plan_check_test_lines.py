"""plan.py check, per-task part: the Test: line and the Done: paths. A grep pattern in a Test: line that holds an unescaped bracket class is an error (grep reads `[...]` as a regex class, so the check runs a different text than it reads); a Done: line that names a path-looking file the task does not list under Predicted paths is an error."""

import os
import re
import shlex

from . import task_text
from .util import read_text

# An escaped pair (`\\`, `\[`) is consumed first, so only an unescaped `[...]` class matches as a class.
BRACKET_CLASS_RE = re.compile(r"\\.|\[[^\]]*\]")
SHELL_SEPARATORS = frozenset({"&&", "||", ";", "|"})
GREP_NAMES = frozenset({"grep", "egrep", "fgrep"})
PATTERN_FLAG = "-e"
# Flags whose next token is a value to skip (not the pattern); `-e` takes the pattern itself.
VALUE_FLAGS = frozenset({"-e", "-f", "-A", "-B", "-C", "-m", "-d", "-D"})
FIXED_LONG_FLAG = "--fixed-strings"
FIXED_LETTERS = frozenset({"F"})


def _grep_pattern(tokens, start) -> tuple[str | None, bool]:
    """-> (the grep pattern token after TOKENS[START:], whether the grep is fixed-string). None when no pattern is found."""
    fixed = tokens[start - 1] == "fgrep"
    value_of = None  # the flag whose value is the next token
    i = start
    while i < len(tokens) and tokens[i] not in SHELL_SEPARATORS:
        tok = tokens[i]
        if value_of is not None:
            if value_of == PATTERN_FLAG:
                return (tok, fixed)
            value_of = None
        elif tok in VALUE_FLAGS:
            value_of = tok
        elif tok == FIXED_LONG_FLAG or (tok.startswith("-") and not tok.startswith("--") and set(tok[1:]) & FIXED_LETTERS):
            fixed = True
        elif not tok.startswith("-"):
            return (tok, fixed)
        i += 1
    return (None, fixed)


def _test_line_errors(line, tid) -> list[str]:
    """`test-line:` errors for one Test: line LINE: a grep pattern with an unescaped bracket class, not fixed-string."""
    try:
        tokens = shlex.split(line)
    except ValueError:
        return []
    errors = []
    for idx, tok in enumerate(tokens):
        if os.path.basename(tok) not in GREP_NAMES:
            continue
        pattern, fixed = _grep_pattern(tokens, idx + 1)
        if pattern is None or fixed:
            continue
        hit = next((m.group() for m in BRACKET_CLASS_RE.finditer(pattern) if m.group().startswith("[")), None)
        if hit:
            errors.append(f"test-line: {tid}: grep pattern `{pattern}` has an unescaped bracket class `{hit}` (escape it as \\[ or use grep -F)")
    return errors


def _is_path_word(word) -> bool:
    """True for a word of path characters that has a `/` or a letter extension (`e.g` and `3.10` are no path)."""
    if not word.replace("_", "").replace("-", "").replace(".", "").replace("/", "").isalnum():
        return False
    ext = os.path.splitext(word)[1]
    return "/" in word or (len(ext) >= 3 and ext[1:3].isalpha())


def _done_paths(text) -> set[str]:
    """Path-looking words the Done: lines name, backticks and punctuation stripped."""
    words = set()
    for _, value in task_text.lines(text, "Done"):
        for raw in value.split():
            word = raw.strip("`'\"(),;:").rstrip(".")  # a leading dot stays: `.claude/x.md` is a path
            if _is_path_word(word):
                words.add(word)
    return words


def check_test_lines(d, tid, repo) -> list[str]:
    """Problems in the Test: lines and Done: paths of task TID (in folder D). `test-line:` and `done-path:` entries are errors. REPO is the repo the task runs in."""
    del repo  # kept for the check_test_lines(d, tid, repo) signature; no check reads it yet
    text = read_text(os.path.join(d, tid + ".md"))
    probs = []
    for line in task_text.field(text, "Test"):
        probs += _test_line_errors(line, tid)
    predicted = set(" ".join(task_text.field(text, "Predicted paths")).replace(",", " ").replace("`", " ").split())
    for word in sorted(_done_paths(text) - predicted):
        probs.append(f"done-path: {tid}: Done names {word} but Predicted paths does not list it")
    return probs
