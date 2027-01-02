"""Shell-word helpers shared by the command guards: the separator splitters and the quote-aware scanner that cuts a command line into segments."""

import re
import shlex
import string
from typing import NamedTuple

ALWAYS = ("\\|\\|", "&&", ";")  # separators every caller splits at
PIPE = "\\|"
AMP = "(?<![<>])&(?!>)"  # a single `&`, not a redirect like `2>&1`, `<&3` or `&>`
NEWLINE = "\\n"
SEPARATORS = {
    (pipe, amp, newline): re.compile("|".join([ALWAYS[0], *([PIPE] if pipe else []), *ALWAYS[1:], *([AMP] if amp else []), *([NEWLINE] if newline else [])]))
    for pipe in (False, True)
    for amp in (False, True)
    for newline in (False, True)
}


def split_commands(cmd, pipe=True, amp=True, newline=True) -> list[str]:
    """Split a command line at `&&`, `||` and `;`, and also at a single `|` (PIPE), a single background `&` (AMP) and a newline (NEWLINE), each only outside quotes, comments and escapes. Pieces are unstripped. A line that ends inside an open quote or an open `[[ ]]` body is cut at every separator, as before the scan."""
    separators = SEPARATORS[(pipe, amp, newline)]
    _, mask, open_quote, _ = _scan_unquoted(cmd)
    if open_quote:  # the scan cannot tell a quoted separator from a cut here: keep the plain cut
        return separators.split(cmd)
    pieces, pos = [], 0
    for m in separators.finditer(mask):
        pieces.append(cmd[pos : m.start()])
        pos = m.end()
    pieces.append(cmd[pos:])
    return pieces


def short_flag(arg, letters) -> bool:
    """True when ARG is a short-option group (`-rnf`, one dash) holding any of LETTERS; `--long` options never match."""
    if not arg.startswith("-"):
        return False
    group = ""
    for c in arg[1:]:
        if c not in string.ascii_letters:
            break
        group += c
    return any(c in letters for c in group)


def starts_command(cmd, names) -> bool:
    """True when a command segment of CMD (split at `&&`, `||`, `;`, `|`, `&`; not at a newline) begins with one of NAMES followed by a blank."""
    for seg in split_commands(cmd, newline=False):
        word = seg.lstrip().split(None, 1)
        if word and word[0] in names and seg.lstrip()[len(word[0]) :][:1].isspace():
            return True
    return False


HEREDOC_OPEN = re.compile(r"<<(-?)[ \t]*(['\"]?)([\w.-]+)\2(?=[\s;&|()<>]|$)")  # the opener with its whole end word, a quoted word too
HERE_STRING = "<<<"


class Opener(NamedTuple):
    """One heredoc opener: its PLACE, its end WORD, what may LEAD the end word on its line and the count of open bodies (DEPTH)."""

    place: int
    word: str
    lead: str
    depth: int


def strip_heredocs(cmd, keep_opener=True) -> str:
    """Drop heredoc bodies and their terminator lines: `<<WORD` (also `<<-`, quoted WORD) up to the first line that is WORD and nothing else. Only an opener
    the shell reads as one counts, so a `<<WORD` in quotes, in a comment, behind a backslash or in `$((...))` leaves the lines after it in place. An
    unterminated heredoc stays, and so does every one in a text whose quotes do not close. KEEP_OPENER False drops the whole heredoc (opener line rest
    included) for a space."""
    out, pos = [], 0
    for opener, line_end, end in _heredocs(cmd) if "<<" in cmd else ():
        out.append(cmd[pos:line_end] if keep_opener else cmd[pos:opener] + " ")
        pos = end
    return "".join(out) + cmd[pos:]


def _heredocs(cmd) -> list[tuple[int, int, int]]:
    """-> (place of the first opener, end of its line, end of the last terminator line) for each line of CMD that opens heredocs."""
    found: list[tuple[int, int, int]] = []
    opened: list[Opener] = []  # those on the line that is read
    dead: set[str] = set()  # words with no terminator line: none after this point has one either
    stack: list[tuple[str | None, str]] = []
    quote, i = None, 0
    while i < len(cmd):
        plain = quote is None
        if plain and cmd[i] == "\n" and opened:
            end = _bodies_end(cmd, i + 1, opened, len(stack), dead)
            if end >= 0:
                found.append((opened[0].place, i, end))
            opened, i = [], max(end, i)
            continue
        j, quote = _heredoc_step(cmd, i, quote, stack, opened)
        if "\n" in cmd[i:j] and not (plain and cmd[i] == "\n"):  # the line goes on in a quote or behind a backslash: where the body starts is not clear
            opened = []
        i = j
    return [] if quote or any(closer == "]]" for _, closer in stack) else found


def _heredoc_step(cmd, i, quote, stack, opened: list[Opener]) -> tuple[int, str | None]:
    """-> (next index, next quote state) for the step at I of CMD (see _step); a heredoc opener there goes to OPENED, and a `<<<` is passed whole."""
    if quote is None:
        if cmd.startswith(HERE_STRING, i):
            return i + len(HERE_STRING), None
        here = HEREDOC_OPEN.match(cmd, i)
        if here:
            opened.append(Opener(i, here.group(3), "\t" if here.group(1) else "", len(stack)))
    return _step(cmd, i, quote, stack)[:2]


def _bodies_end(cmd, start, opened, depth, dead: set[str]) -> int:
    """-> the index just after the terminator line of the last of the heredocs OPENED, whose bodies follow each other from START; -1 when one has no terminator
    (its word goes to DEAD) or was opened in a `$(...)` or `((...))` that is closed by now (DEPTH: the count of open bodies)."""
    end = start - 1
    for _, word, lead, level in opened:
        if level != depth or lead + word in dead:
            return -1
        end = heredoc_end(cmd, end + 1, word, lead)
        if end < 0:
            dead.add(lead + word)
            return -1
    return end


def heredoc_end(cmd, start, word, lead=None) -> int:
    """-> index just after the first line from `start` that is `word`, or -1. LEAD: the characters that may stand before the word, as the shell takes it
    (a tab behind `<<-`, else none); None allows blanks around it."""
    while start <= len(cmd):
        eol = cmd.find("\n", start)
        stop = len(cmd) if eol < 0 else eol
        line = cmd[start:stop]
        if (line.strip(" \t") if lead is None else line.lstrip(lead) if lead else line) == word:
            return stop
        if eol < 0:
            return -1
        start = eol + 1
    return -1


# a `&` that follows `<` or `>` (`2>&1`, `>&2`) or precedes `>` (`&>o`) is a redirect, not a background cut; subshell, group and backtick bodies split too: a git or test call inside them is its own segment; a pipe or `||` is found by _scan_unquoted, not here (a quoted `a||b` stays one segment)
SEGMENT_SPLIT_RE = re.compile(r"&&|;|(?<![<>])&(?!>)|\n|[(){}`]")
COMMENT_WORD_BREAK = " \t\n;&|("  # the characters that let a following unquoted `#` start a shell comment
# what must end the text before a command word: a separator, an opener, a shell keyword or the start; `[[` after an argument (`echo [[`) is a word, not a test
COMMAND_START_RE = re.compile(r"(?:^|[;&|(`{!\n]|(?<!\w)(?:if|then|do|else|elif|while|until|coproc|time(?:[ \t]+-p)?))[ \t]*$")
CASE_WORD_RE = re.compile(r"\bcase\b")
BACKTICK_ESCAPE_RE = re.compile(r"\\([\\`$])")  # the backslash the shell removes inside a backtick body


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


def _escape_prefix_step(cmd, i) -> tuple[int, str | None] | None:
    """-> (next index, next quote state) when the character at I of CMD outside quotes starts a two-character prefix: a backslash escapes the next character, `$$` is the PID (a whole word, so a following `'` opens a plain quote), and `$'` opens an ANSI-C run; None otherwise."""
    c = cmd[i]
    nxt = cmd[i + 1 : i + 2]
    if c == "\\" or (c == "$" and nxt == "$"):
        return i + 2, None
    if c == "$" and nxt == "'":
        return i + 2, "$"
    return None


def _unquoted_step(cmd, i, stack: list[tuple[str | None, str]]) -> tuple[int, str | None, tuple[int, int] | None]:
    """-> (next index, next quote state, cut span or None) for the character at I of CMD outside quotes: a backslash escapes the next character, `$'` opens an ANSI-C run, `'`/`\"` open a quote, `(` opens a body, a `)` or backtick that closes an open body restores its quote; `${` opens a `}` body and `[[` a `]]` body (their `#` is a word, not a comment); a `|` is a pipe cut of 1 char and a `||` a cut of 2 chars."""
    prefix = _escape_prefix_step(cmd, i)
    if prefix is not None:
        return prefix[0], prefix[1], None
    c = cmd[i]
    if c in "'\"":
        return i + 1, c, None
    closed = _close_body(cmd, i, stack)
    if closed is not None:
        return closed[0], closed[1], None
    opened = _open_body(cmd, i, stack)
    if opened is not None:
        return opened, None, None
    if c == "|":
        width = 2 if cmd[i + 1 : i + 2] == "|" else 1
        return i + width, None, (i, i + width)
    return i + 1, None, None


def _open_body(cmd, i, stack: list[tuple[str | None, str]]) -> int | None:
    """-> the index after the opener when the characters at I of CMD open a body outside quotes (`${` closes at `}`, `[[` at `]]` and only in command position, `(` at `)`, a backtick at a backtick), pushing the body on STACK; None otherwise."""
    two = cmd[i : i + 2]
    if two == "${":
        closer, width = "}", 2
    elif two == "[[" and COMMAND_START_RE.search(cmd, 0, i):
        closer, width = "]]", 2
    elif cmd[i] in "()`":
        closer, width = (")" if cmd[i] == "(" else "`"), 1
    else:
        return None
    stack.append((None, closer))
    return i + width


def _close_body(cmd, i, stack: list[tuple[str | None, str]]) -> tuple[int, str | None] | None:
    """-> (next index, quote to restore) when the characters at I of CMD close the innermost open body on STACK (its closer `}`, `]]`, `)` or backtick); None otherwise."""
    if not stack:
        return None
    closer = stack[-1][1]
    if cmd[i : i + len(closer)] != closer:
        return None
    return i + len(closer), stack.pop()[0]


def _escaped(cmd, i) -> bool:
    """-> True when the character at I of CMD is escaped: an odd run of backslashes right before it."""
    k = i
    while k > 0 and cmd[k - 1] == "\\":
        k -= 1
    return (i - k) % 2 == 1


def _comment_start(cmd, i, stack: list[tuple[str | None, str]]) -> bool:
    """-> True when the `#` at I of CMD, outside quotes, starts a comment: it opens a word, so the character before it is a word break (space, tab, newline, `;`, `&`, `|`, `(`) that is not escaped, and no `${` or `[[` body is open (a `#` inside one is a word character)."""
    if cmd[i] != "#" or any(closer in ("}", "]]") for _, closer in stack):
        return False
    return i == 0 or (cmd[i - 1] in COMMENT_WORD_BREAK and not _escaped(cmd, i - 1))


def _step(cmd, i, quote, stack: list[tuple[str | None, str]]) -> tuple[int, str | None, tuple[int, int] | None, bool]:
    """-> (next index, next quote state, pipe cut or None, kept) for the step at I of CMD: KEPT is False for a quoted, escaped or comment character, which a metacharacter test must not see. A comment runs to the next newline, which is left for the caller."""
    if quote == '"':
        j, q = _double_quote_step(cmd, i, stack)
        return j, q, None, False
    if quote:  # single quotes or an ANSI-C `$'...'` run: literal, closed by its quote
        j, q = _quote_step(cmd, i, quote)
        return j, q, None, False
    if _comment_start(cmd, i, stack):
        end = cmd.find("\n", i)
        return (len(cmd) if end < 0 else end), None, None, False
    j, q, cut = _unquoted_step(cmd, i, stack)
    return j, q, cut, cmd[i] != "\\"


PIPE_RUN_RE = re.compile(r"\|\|?")


def _scan_unquoted(cmd) -> tuple[list[tuple[int, int]], str, str | None, bool]:
    """-> (the span of each pipe of CMD outside quotes, MASK, the quote still open at the end or None, True when a `[[` body is still open at the end). A pipe is each `|` outside single quotes, double quotes, ANSI-C `$'...'` runs and comments, and each `||` outside them; a backslash escapes the next character outside single quotes, so `\\"` is not a quote. A `$(...)` or backtick inside double quotes runs a command, so its body is unquoted: a pipe there is a pipe. MASK is CMD with every quoted, escaped or comment character replaced by `_`. One linear scan; STACK holds the quote state to restore at the close of each open `(`, `$(` or backtick body. An open `[[` body fails closed: its `#` and quotes do not end where the scan thinks, so the pipes and MASK are the plain text of CMD."""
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
    bracket_open = any(closer == "]]" for _, closer in stack)
    if bracket_open:
        return [m.span() for m in PIPE_RUN_RE.finditer(cmd)], cmd, quote, True
    return pipes, "".join(mask), quote, False


def unquoted_text(cmd) -> str:
    """-> CMD with every character outside quotes, comments and escapes kept and every other character `_`: a metacharacter test reads this, so a quoted `|`, `(` or `&` is not one."""
    return _scan_unquoted(cmd)[1]


def quote_undecided(cmd) -> bool:
    """-> True when CMD ends inside an open quote or an open `[[` body, so which of its characters are quoted cannot be decided from the text."""
    _, _, open_quote, bracket_open = _scan_unquoted(cmd)
    return open_quote is not None or bracket_open


# an output or input redirect with its target, found in the mask of a command: a quoted blank there is `_`. A digit belongs to it only as a whole word.
REDIRECT_RE = re.compile(r"(?:(?<![^\s;&|(])\d+|&)?(?:(?P<out>>>|>\||>&|<>|>)|<<<|<&|<)[ \t]*(?P<target>[^\s;&|()<>`]*)")


def _comment_spans(cmd, mask) -> list[tuple[int, int]]:
    """-> the span of each comment of CMD: a `#` that MASK (unquoted_text) hides although the character before it is an unquoted word break."""
    spans, end = [], 0
    for i, c in enumerate(cmd):
        if c == "#" and i >= end and mask[i] == "_" and (i == 0 or mask[i - 1] in COMMENT_WORD_BREAK):
            end = cmd.find("\n", i) if "\n" in cmd[i:] else len(cmd)
            spans.append((i, end))
    return spans


def redirect_targets(cmd) -> list[str]:
    """-> the file each output redirect of CMD names, quotes removed."""
    targets = []
    for m in REDIRECT_RE.finditer(unquoted_text(cmd)):
        if m.group("out"):
            word = cmd[m.start("target") : m.end("target")]
            try:
                targets.extend(shlex.split(word)[:1])
            except ValueError:
                targets.append(word)
    return targets


def drop_redirects(cmd) -> str:
    """-> CMD with each redirect (operator and target) and each comment replaced by a blank."""
    mask = unquoted_text(cmd)
    out, pos = [], 0
    for start, end in sorted([m.span() for m in REDIRECT_RE.finditer(mask)] + _comment_spans(cmd, mask)):
        out.append(cmd[pos:start])
        pos = max(pos, end)
    return " ".join([*out, cmd[pos:]])


SEPARATOR_MASK = str.maketrans(dict.fromkeys(";&|\n", "_"))


def quote_masked(cmd) -> str:
    """-> CMD of the same length with each `;`, `&`, `|` and newline inside a quote run (single, double or ANSI-C) replaced by `_`; quote marks, escapes and every other character stay. A line that ends inside an open quote or an open `[[` body is returned unchanged, so its separators still cut."""
    _, _, open_quote, bracket_open = _scan_unquoted(cmd)
    if open_quote or bracket_open:
        return cmd
    out: list[str] = []
    quote = None
    stack: list[tuple[str | None, str]] = []
    i = 0
    while i < len(cmd):
        j, next_quote, _, _ = _step(cmd, i, quote, stack)
        chunk = cmd[i:j]
        out.append(chunk.translate(SEPARATOR_MASK) if quote else chunk)
        quote = next_quote
        i = j
    return "".join(out)


WORD_RE = re.compile(r"""(?:\\.|'[^']*'|"(?:\\.|[^"\\])*"|[^\s\\'"])+""", re.S)  # one shell word, its quotes and escapes kept
NULL_REDIRECT_RE = re.compile(r"(?<=\s)\d?>\s*/dev/null(?=\s|$)|(?<=\s)2>&1(?=\s|$)")  # a redirect that writes no file
VARIABLE_RE = re.compile(r"\$[\w{(@*#?!-]")  # what the shell replaces outside single quotes


def plain_words(cmd) -> list[str] | None:
    """-> the words of CMD with their quotes, read as the shell reads them: an escaped quote inside double quotes ends nothing. None when CMD is more than
    one command with literal arguments: a quote is left open, or it holds a variable, a substitution, a group, or a redirect other than to /dev/null."""
    text = NULL_REDIRECT_RE.sub(" ", cmd)
    literal = re.sub(r"\\.|'[^']*'", "_", text)
    if quote_undecided(text) or any(c in unquoted_text(text) for c in "<>()`;&|\n") or VARIABLE_RE.search(literal):
        return None
    return WORD_RE.findall(cmd)


CONTINUATION_RE = re.compile(r"\\\n")


def join_continuations(cmd) -> str:
    """-> CMD with each backslash-newline that continues a line replaced by one space. A newline that ends a comment is a real line end, so the scanner keeps it and it stays."""
    mask = _scan_unquoted(cmd)[1]
    out: list[str] = []
    pos = 0
    for m in CONTINUATION_RE.finditer(cmd):
        if mask[m.end() - 1] == "_":  # the scanner masked the newline (escaped or quoted): a continuation
            out += [cmd[pos : m.start()], " "]
            pos = m.end()
    out.append(cmd[pos:])
    return "".join(out)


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
    pipes, mask, _, _ = _scan_unquoted(cmd)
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
