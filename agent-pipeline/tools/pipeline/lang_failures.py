"""What the output of a test run says, for any runner in the table configuration.languages: which tests failed, where they lie, whether the run held a test at
all, whether it ended early, which package it misses. Output that no row reads gives no failure: the caller compares it line by line or says so."""

import collections
import re
from typing import NamedTuple

from .configuration.languages import (
    CARGO_UNIT,
    DETAILS,
    EMPTY_RUNS,
    FAIL_FORMATS,
    FILELESS_FORMATS,
    INCOMPLETE_RUNS,
    INDENTED,
    LANGUAGES,
    NO_FILES,
    NO_TEST_RE,
    NOT_STARTED_RE,
    PROGRESS_RES,
    REPEATS,
    FailFormat,
    Language,
)
from .lang_tests import command_language, is_test_file, names_a_filter, words_of

ID_POSITION_RE = re.compile(r"(?<=\S):\d+:\d+(?= )| \(line \d+\)$")  # where a test stands in its file: no part of its name


class Failure(NamedTuple):
    """One failure a run names: the row that read it, its id (the same in two runs), the file, package or target it lies in ("" = not said), what kind of
    place that is, whether it names no single test, and whether that is because its file did not build or load."""

    runner: str
    id: str
    at: str
    unit: str
    whole: bool
    unloaded: bool

    @property
    def target(self) -> tuple[str, ...]:
        """The words that run its file, package or target again; () when the output does not say where it lies."""
        return tuple(self.at.split()) if self.unit == CARGO_UNIT else (self.at,) if self.at else ()


class _Reader:
    """Reads the lines of an output with one FailFormat; `found` holds the failures."""

    def __init__(self, fmt: FailFormat) -> None:
        self.fmt, self.active, self.found = fmt, not fmt.start, list[Failure]()
        self.place, self.named = "", True  # the place above the line, and whether a test was named there
        self.waiting: list[str] = []  # tests whose place comes below them
        self.suites: list[tuple[int, str]] = []  # (indent, name) of the suites around the line
        self.leaves: dict[str, list[str]] = collections.defaultdict(list)  # failed test of the tree above `start` -> its names with their suites, in order
        self.started = False

    def _suite_path(self, indent: str, test: str) -> str:
        """-> TEST with the names of the suites that hold a line of this INDENT."""
        return " > ".join([*(name for deep, name in self.suites if deep < len(indent)), test])

    def _in_tree(self, line: str) -> bool:
        """-> True when LINE is a failed test in the tree of all tests; a suite line only moves the place."""
        if self.fmt.suite and (m := re.search(self.fmt.suite, line)):
            self.suites = [s for s in self.suites if s[0] < len(m[1])] + [(len(m[1]), m[2])]
        elif self.fmt.leaf and not self.active and (m := re.search(self.fmt.leaf, line)):
            self.leaves[m[2]].append(self._suite_path(m[1], m[2]))
            return True
        return False

    def _add(self, test: str, at: str, whole: bool) -> None:
        name = ID_POSITION_RE.sub("", test.strip())
        whole = whole or bool(self.fmt.at and name == at)
        unloaded = whole and not self.fmt.repeats
        self.found.append(Failure(self.fmt.name, name if not at or at in name else f"{at} {name}", at, self.fmt.unit, whole or self.fmt.programs, unloaded))

    def _leave(self) -> None:
        """End the place above: when it failed and named no test, it failed as a whole."""
        if self.place and not self.named and self.fmt.at_fails:
            self._add(self.place, self.place, True)
        self.place, self.named = "", True

    def _arrive(self, at: str) -> None:
        if not self.fmt.at_follows:
            self._leave()
            self.place, self.named = at, False
            return
        for test in self.waiting:
            self._add(test, at, False)
        if not self.waiting and self.fmt.at_fails:
            self._add(at, at, True)
        self.waiting.clear()

    def _test(self, m: re.Match, whole: bool) -> None:
        groups = m.groupdict()
        test, at = groups.get("test") or m[1], groups.get("at") or self.place
        self.named = True
        if self.fmt.leaf:
            test = self.leaves[test].pop(0) if self.leaves[test] else test
        elif self.fmt.suite:
            test = self._suite_path(m.string[: len(m.string) - len(m.string.lstrip())], test)
        if self.fmt.at_follows and not whole:
            self.waiting.append(test)
        else:
            self._add(test, at, whole)

    def _moves(self, line: str) -> bool:
        """-> True when LINE starts or ends the part of the output that names tests."""
        if self.fmt.start and re.search(self.fmt.start, line):
            self.active = self.started = True
        elif self.active and self.fmt.stop and re.search(self.fmt.stop, line):
            self.active = not self.fmt.start
            self._leave()
        else:
            return False
        return True

    def takes(self, line: str) -> bool:
        """-> True when LINE names a failure or its place."""
        if self._moves(line):
            return self.active  # the line that starts the part says nothing else
        if self._in_tree(line):
            return True
        if self.fmt.at and (m := re.search(self.fmt.at, line)):
            self._arrive(m[1])
            return True
        reads_tests = self.active and (self.place or self.fmt.at_follows or not self.fmt.at)
        if reads_tests and self.fmt.test and (m := re.search(self.fmt.test, line)):
            self._test(m, False)
            return True
        if self.fmt.whole and (m := re.search(self.fmt.whole, line)):
            self._test(m, True)
            return True
        return False

    def end(self) -> None:
        """The output is over: a test that still waits for its place has none."""
        self._leave()
        for test in self.waiting:
            self._add(test, "", False)
        self.waiting.clear()
        for test in [t for tests in self.leaves.values() for t in tests] if not self.started else []:
            self._add(test, "", False)  # the run ended before it listed its failures


def _parts(lines: list[str], rows: tuple[tuple[str, str], ...]) -> set[int]:
    """-> the indexes of the LINES between a start and a stop line of ROWS. A part that never stops is none, unless it ends with its indent: the lines of
    another program may stand in it."""
    inside: set[int] = set()
    for start, stop in rows:
        opened: int | None = None
        for i, line in enumerate(lines):
            if opened is not None and re.search(stop, line):
                inside.update(range(opened + 1, i))
                opened = None
            if opened is None and re.search(start, line):
                opened = i
        if opened is not None and INDENTED in stop:
            inside.update(range(opened + 1, len(lines)))
    return inside


def _read_formats(lines: list[str], left: set[int]) -> tuple[list[Failure], set[int]]:
    """-> (the failures that the lines of LINES with an index in LEFT name, the indexes that no format reads for sure)."""
    found, loose = list[Failure](), set[int]()
    for fmt in FAIL_FORMATS:
        reader = _Reader(fmt)
        taken = {i for i in sorted(left) if reader.takes(lines[i])}
        reader.end()
        left = left - taken
        if fmt.name in FILELESS_FORMATS:
            loose |= taken
        sums_up = fmt.repeats and any(not f.whole for f in found)
        found += [f._replace(whole=False) for f in reader.found] if sums_up else reader.found
    return found, left | loose


def read_failures(text: str) -> tuple[list[Failure], list[str]]:
    """-> (the failures that TEXT names, as often as it names them, the lines that name neither a failure nor its place nor its details). A line that only
    looks like a failure (`ERROR: ...`, FILELESS_FORMATS) stays among the lines."""
    lines = text.splitlines()
    twice = _parts(lines, REPEATS)
    lines = [line for i, line in enumerate(lines) if i not in twice]
    no_test = {i for i, line in enumerate(lines) if NO_TEST_RE.search(line)}
    found, left = _read_formats(lines, set(range(len(lines))) - no_test)
    return found, [lines[i] for i in sorted((left | no_test) - _parts(lines, DETAILS))]


def failures(text: str) -> list[Failure]:
    """-> the failures that the output TEXT names, in the order of the table, each id once."""
    return list({f.id: f for f in read_failures(text)[0]}.values())


def is_progress(line: str) -> bool:
    """-> True when LINE says what a run did (a passed test, a build step, a count), not what it found."""
    return any(rx.search(line) for rx in PROGRESS_RES)


def stops(text: str) -> collections.Counter[str]:
    """-> why parts of the run of TEXT ended before all their tests ran: how often each reason shows."""
    found = {why: len(re.findall(shows, text, re.M)) for shows, ran_on, why in INCOMPLETE_RUNS if not (ran_on and re.search(ran_on, text, re.M))}
    return +collections.Counter(found)


def incomplete(text: str) -> str:
    """-> why the run of TEXT ended before all its tests ran, "" when nothing shows that."""
    return next(iter(stops(text)), "")


def not_started(text: str) -> bool:
    """-> True when the red output TEXT says that the runner took none of the files or targets it got: no test was judged."""
    return NOT_STARTED_RE.search(text) is not None


def ran_no_test(text: str) -> str:
    """-> the runner whose green output TEXT says that no test ran in any part of it, "" when a test ran or no row reads it."""
    return next((name for name, empty, ran in EMPTY_RUNS if re.search(empty, text, re.M) and not re.search(ran, text, re.M)), "")


def _all_words(argv: list[str]) -> list[str]:
    """-> the words of ARGV, those of a shell string in it (`sh -c 'go test -run X'`) included."""
    return [w for word in argv for w in (words_of(word) if " " in word else [word])]


def picked_nothing(argv: list[str], text: str) -> str:
    """-> what to tell when the green run ARGV picked its tests by name and its output TEXT says that none ran; "" otherwise."""
    runner = ran_no_test(text)
    words = _all_words(argv) if runner else []
    if runner == NO_FILES and any("*" in w or is_test_file(w) for w in words):
        return "no test ran: the files it was given match none"
    lang = command_language(words)
    if not lang or not (names_a_filter(words, lang)):
        return ""
    return f"no test ran: the name filter matches none ({runner})"


def missing_package(text: str) -> tuple[Language, str] | None:
    """-> (language, package) of the first package that TEXT names as not installed, None when it names none."""
    for lang in LANGUAGES:
        if lang.imports and (m := re.search(lang.imports, text)):
            return lang, next(g for g in m.groups() if g)
    return None
