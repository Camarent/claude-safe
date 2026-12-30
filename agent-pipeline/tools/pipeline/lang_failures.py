"""What the output of a test run says, for any runner in the table configuration.languages: which tests failed, where they lie, whether the run held a test at
all, whether it ended early, which package it misses. Output that no row reads gives no failure: the caller compares it line by line or says so."""

import re
from typing import NamedTuple

from .configuration.languages import CARGO_UNIT, EMPTY_RUNS, FAIL_FORMATS, INCOMPLETE_RUNS, LANGUAGES, PROGRESS_RES, FailFormat, Language
from .lang_tests import command_language, picks_by_name, words_of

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
        if self.fmt.at_follows and not whole:
            self.waiting.append(test)
        else:
            self._add(test, at, whole)

    def _moves(self, line: str) -> bool:
        """-> True when LINE starts or ends the part of the output that names tests."""
        if self.fmt.start and re.search(self.fmt.start, line):
            self.active = True
        elif self.active and self.fmt.stop and re.search(self.fmt.stop, line):
            self.active = not self.fmt.start
            self._leave()
        else:
            return False
        return True

    def takes(self, line: str) -> bool:
        """-> True when LINE names a failure or its place."""
        if self._moves(line):
            return False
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


def read_failures(text: str) -> tuple[list[Failure], list[str]]:
    """-> (the failures that TEXT names, as often as it names them, the lines that name neither a failure nor its place)."""
    left, found = text.splitlines(), list[Failure]()
    for fmt in FAIL_FORMATS:
        reader = _Reader(fmt)
        left = [line for line in left if not reader.takes(line)]
        reader.end()
        sums_up = fmt.repeats and any(not f.whole for f in found)
        found += [f._replace(whole=False) for f in reader.found] if sums_up else reader.found
    return found, left


def failures(text: str) -> list[Failure]:
    """-> the failures that the output TEXT names, in the order of the table, each id once."""
    return list({f.id: f for f in read_failures(text)[0]}.values())


def is_progress(line: str) -> bool:
    """-> True when LINE says what a run did (a passed test, a build step, a count), not what it found."""
    return any(rx.search(line) for rx in PROGRESS_RES)


def incomplete(text: str) -> str:
    """-> why the run of TEXT ended before all its tests ran, "" when nothing shows that."""
    for shows, ran_on, why in INCOMPLETE_RUNS:
        if re.search(shows, text, re.M) and not (ran_on and re.search(ran_on, text, re.M)):
            return why
    return ""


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
    lang = command_language(words)
    if not lang or not (lang.name == "rust" or any(picks_by_name(w, lang)[0] for w in words)):  # a plain word is a name filter of cargo
        return ""
    return f"no test ran: the name filter matches none ({runner})"


def missing_package(text: str) -> tuple[Language, str] | None:
    """-> (language, package) of the first package that TEXT names as not installed, None when it names none."""
    for lang in LANGUAGES:
        if lang.imports and (m := re.search(lang.imports, text)):
            return lang, next(g for g in m.groups() if g)
    return None
