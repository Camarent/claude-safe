"""The busy-loop rule of cmd_guard: a loop that waits without a sleep spins the CPU."""

import re

from pipeline.configuration import BUSY_LOOP_NOOP, BUSY_LOOP_WAIT

# a while, until or C-style for loop: its head, then its body between `do` and `done`; head and body stop at the next `do`, so a nested
# loop is matched on its own
BUSY_LOOP = re.compile(
    r"(?:^|[;&|\n({)!]|\b(?:then|do|else)\b)\s*(?:time(?:\s+-p)?\s+)?(?:(?:while|until)\b|for\s*\(\([^)]*\)\))"
    r"(?P<head>(?:(?!\bdo\b).)*?)\bdo\b(?P<body>(?:(?!\bdo\b).)*?)\bdone(?![\w.-])",
    re.S,
)
BUSY_LOOP_QUOTED = re.compile(
    r"'[^']*'|\"[^\"]*\"|(?P<comment>(?<![^\s;&|(])#[^\n]*)"
)  # a quoted span or a comment: not shell code, so busy_loop_why blanks it
# a BUSY_LOOP_WAIT word run as a command in a loop head: at the head start or after a separator or `!`, behind any `NAME=value` prefixes
BUSY_LOOP_HEAD_WAIT = re.compile(r"(?:^|[;&|(!\n])\s*(?:\w+=\S*\s+)*(?:" + "|".join(sorted(BUSY_LOOP_WAIT)) + r")(?![\w.-])")


def busy_loop_why(text):
    """-> deny reason when TEXT (the strip_quotes form of a command) holds a loop whose body does no work:
    empty, or only BUSY_LOOP_NOOP words, each cut at ; & or newline. A loop whose head runs a waiting
    command (BUSY_LOOP_WAIT), or whose body sleeps or does work, passes; quoted text and comments are
    no loop and no work. Else ''."""
    bare = BUSY_LOOP_QUOTED.sub(lambda span: "" if span.group("comment") else "_" * len(span.group(0)), text)
    for loop in BUSY_LOOP.finditer(bare):
        if BUSY_LOOP_HEAD_WAIT.search(loop.group("head")):
            continue
        parts = [part.strip() for part in re.split(r"[;&\n]", loop.group("body"))]
        if all(not part or part in BUSY_LOOP_NOOP for part in parts):
            return (
                "A loop whose body does no work spins the CPU. To wait, end the turn and take the background command's notification, "
                "or use a loop that sleeps between checks (`until <test>; do sleep <seconds>; done`)."
            )
    return ""
