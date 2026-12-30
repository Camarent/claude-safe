"""What the pipeline knows about the tests of each language and test runner: which file is a test, how a command runs one file, how a run names what failed,
how it says that no test ran. The readers are lang_tests (files and commands) and lang_failures (output). To add a language or a runner, add a row:
no other code names one. What no row covers gives a visible note, never a pass."""

import re
from typing import NamedTuple

FILE_UNIT = "file"  # a run takes the path of a test file
GO_UNIT = "go-package"  # a run takes the folder of a test file: `./internal/store`
CARGO_UNIT = "cargo-target"  # a run takes the target of a test file: `--test store`, `--lib`
CTEST_UNIT = "ctest-name"  # a run takes a pattern of test names, by the stem of the test file; only a project template can give it


class Language(NamedTuple):
    """The test files of one language and the commands that run them."""

    name: str
    exts: tuple[str, ...]  # file extensions, without the dot
    runners: tuple[str, ...]  # command words that run its tests, by base name; two words mean the second follows the first (`go test`)
    unit: str = FILE_UNIT
    paths: str = ""  # regex of a repo path that is a test file, besides the names of planning.AFFECTED_TEST_NAME_RE
    inline: str = ""  # regex of a test inside a source file
    body: str = ""  # regex that a file of `paths` holds when it is a test; without it, it is a helper of the tests beside it
    name_opts: tuple[str, ...] = ()  # options that pick tests by name; each takes a value
    name_flags: tuple[str, ...] = ()  # options without a value that narrow or widen such a pick
    value_opts: tuple[str, ...] = ()  # the only kept options whose value is the next word; () = any kept option may take the next word
    folder_opt: str = ""  # the option that runs the command in another folder
    rest: str = ""  # the word after which the options are those of the test program ...
    rest_opts: tuple[str, ...] = ()  # ... of which only these are kept, with their value; () = all
    any_name: bool = False  # its runners take test files of any name, so a code file in a test folder that no rule reads is named as not checked
    imports: str = ""  # regex whose group is the package that an output names as not installed


LANGUAGES = (
    Language(
        "python",
        ("py",),
        ("pytest", "py.test", "ptest.py", "ptest", "unittest"),
        name_opts=("-k", "--deselect"),  # -m stays: it names a kind of test the project deselects by default, such as `browser`
        imports=r"No module named '?([\w.]+)",
    ),
    Language(
        "javascript",
        ("ts", "tsx", "mts", "cts", "js", "jsx", "mjs", "cjs"),
        ("node", "npm", "npx", "pnpm", "yarn", "bun", "deno", "jest", "vitest", "mocha", "playwright", "tsx"),
        paths=r"(?:.*/)?__tests__/[^/]+\.[cm]?[jt]sx?",
        body=r"(?<![.\w])(?:describe|it|test)(?:\.\w+)*\s*\(",
        name_opts=("-t", "--testNamePattern", "--test-name-pattern", "--test-skip-pattern", "-g", "--grep", "--fgrep"),
        name_flags=("--grep-invert", "--invert"),
        any_name=True,
        imports=r"Cannot find (?:package|module) '((?:@[\w.-]+/)?[\w-][\w.-]*)(?:/[^']*)?'",  # a relative or absolute path is a file of the repo
    ),
    Language(
        "go",
        ("go",),
        ("go test",),
        unit=GO_UNIT,
        name_opts=("-run", "--run", "-skip", "--skip"),
        value_opts=tuple(
            "-" + name
            for name in [
                "tags",
                "count",
                "timeout",
                "cpu",
                "parallel",
                "p",
                "mod",
                "modfile",
                "vet",
                "exec",
                "o",
                "shuffle",
                "overlay",
                "ldflags",
                "gcflags",
                "asmflags",
                "bench",
                "benchtime",
                "outputdir",
                "coverprofile",
                "covermode",
                "coverpkg",
                "cpuprofile",
                "memprofile",
            ]
        ),
        folder_opt="-C",
        rest="-args",
        imports=r"no required module provides package ([\w./-]+)|cannot find module providing package ([\w./-]+)",
    ),
    Language(
        "rust",
        ("rs",),
        ("cargo test", "cargo nextest"),
        unit=CARGO_UNIT,
        paths=r"(?:.*/)?tests/[^/]+\.rs",  # each file there is one test target; a file in a folder below it is a helper module
        inline=r"#\[(?:\w+::)*test\b",
        name_opts=("--test", "--bench", "--example", "--bin", "-p", "--package", "--manifest-path", "--exclude", "-E", "--filter-expr"),
        name_flags=("--lib", "--bins", "--tests", "--benches", "--examples", "--all-targets", "--doc", "--workspace", "--all"),
        value_opts=("--features", "-F", "--profile", "--target", "--target-dir", "--config", "--color", "-j", "--jobs", "-Z", "--message-format"),
        folder_opt="-C",
        rest="--",
        rest_opts=("--test-threads",),
        imports=r"no matching package named `([\w-]+)` found",
    ),
    Language(
        "cpp",
        ("cpp", "cc", "cxx", "c"),
        ("ctest",),
        unit=CTEST_UNIT,
        paths=r"(?:.*/)?tests?/[^/]+\.c(?:pp|c|xx)?|(?:.*/)?\w*(?:_unittest|_tests|[a-z]Tests?)\.c(?:pp|c|xx)?",
        name_opts=("-R", "--tests-regex", "-E", "--exclude-regex", "-L", "--label-regex"),
        imports=r"fatal error: ([\w./+-]+): No such file or directory",
    ),
)
# folders whose code files are tests in most projects: a changed code file there that no rule reads as a test is named as not checked
TEST_DIRS = frozenset({"test", "tests", "spec", "specs", "__tests__"})
CODE_EXTS = (
    "py",
    "js",
    "mjs",
    "cjs",
    "jsx",
    "ts",
    "tsx",
    "mts",
    "cts",
    "rs",
    "go",
    "c",
    "cc",
    "cpp",
    "cxx",
    "h",
    "hpp",
    "hxx",
)  # with an outline and a search index
OTHER_CODE_EXTS = ("java", "kt", "kts", "scala", "cs", "fs", "rb", "php", "swift", "ex", "exs", "clj", "hs", "ml", "lua", "zig", "dart", "m", "mm", "sh")

PACKAGE_MANAGERS = ("npm", "pnpm", "yarn", "bun")  # they run a script of a package.json
PACKAGE_OPTS = ("-w", "--workspace", "--prefix", "-C", "--dir", "--cwd", "--filter", "-F", "workspace")  # the next word is the package it is run in
# a Go test file whose name ties it to a platform
GO_PLATFORM_RE = (
    r"_(?:aix|android|darwin|dragonfly|freebsd|illumos|ios|js|linux|netbsd|openbsd|plan9|solaris|wasip1|windows|"
    r"386|amd64|arm|arm64|loong64|mips\w*|ppc64\w*|riscv64|s390x|wasm)_test\.go$"
)
GO_BUILD_RE = r"(?m)^//(?:go:build| ?\+build) (.+)$"  # the build constraint of a Go file
RUST_FEATURE_RE = r"#!?\[cfg\((?!not\()[^\]]*?feature\s*=\s*\"([^\"]+)\""  # the feature that code of a Rust file needs
# how a file names the files of the repo it uses (lang_users)
JS_IMPORT_RE = r"""(?:\bfrom|\bimport|\brequire\(|\bimport\()\s*['"](\.[^'"]*)['"]"""
GO_IMPORT_RE = r'(?m)^\s*(?:import\s+)?(?:[\w.]+\s+)?"([\w.~/-]+)"\s*(?://.*)?$'
INCLUDE_RE = r'(?m)^\s*#\s*include\s*[<"]([^>"]+)[>"]'
CRATE_DEP_RE = r'\bpath\s*=\s*"([^"]+)"'

BUILD_WORDS = frozenset({"--build", "--build-and-test", "make", "ninja"})  # a command with one of these builds the C++ programs itself
STALE_BUILD = "ctest runs the programs as they were built: the change is in the run only when the command builds first"

SCRIPT_RUNNERS = ("python", "node", "deno", "bun", "tsx", "ts-node", "bash", "sh", "ruby", "perl")  # words before the script of a command


class FailFormat(NamedTuple):
    """How the output of one test runner names what failed. Every regex reads one line. A failure is known by the file, package or target it lies in and by
    its test name; one that names no single test (`whole`) can hide a second failure behind the first."""

    name: str
    test: str = ""  # group 1: the failed test; a group `at`: the file it lies in, when the line itself says it
    at: str = ""  # group 1: the file, package or target of the failed tests around the line
    at_follows: bool = False  # the `at` line comes after its tests
    at_fails: bool = False  # an `at` line is itself a failure when it has no test (else it is only a place)
    start: str = ""  # the tests are only read after such a line ...
    stop: str = ""  # ... and up to such a line
    whole: str = ""  # group 1: a file, package or program that failed as a whole: it did not build or load
    programs: bool = False  # its tests are whole programs
    repeats: bool = False  # next to tests that another row names, its lines only sum those up
    unit: str = FILE_UNIT  # what `at` names
    suite: str = ""  # group 1: the indent, group 2: the name of a suite whose tests follow below it, deeper
    leaf: str = ""  # groups 1 and 2, the same of a failed test, in a tree of all tests that comes before `start`


PYTEST = "pytest"  # the format whose ids hold their file
_JS_SRC = r"[^\s\[\]|]+\.[cm]?[jt]sx?"
FAIL_FORMATS = (  # the first row that reads a line takes it
    FailFormat(
        "go",
        test=r"^\s*--- FAIL: (.+?) \([\d.]+s\)",
        at=r"^FAIL\t(\S+)(?:\t[\d.]+s)?$",
        at_follows=True,
        at_fails=True,
        whole=r"^FAIL\t(?P<test>(?P<at>\S+) \[(?:build|setup) failed\])",
        unit=GO_UNIT,
    ),
    FailFormat("nextest", test=r"^\s+(?:FAIL|TIMEOUT|SIG[A-Z]+) \[\s*[\d.]+s\]\s+(?:\(\s*\d+/\d+\)\s+)?(\S.*)$"),
    FailFormat(
        "cargo",
        test=r"^    (\S.*)$",
        at=r"^error: (?:doc)?test failed, to rerun pass `(.+)`",
        at_follows=True,
        start=r"^failures:$",
        stop=r"^\s*$",
        whole=r"^error: (could not compile .+?)(?: due to .*)?$",
        unit=CARGO_UNIT,
    ),
    FailFormat("vitest", test=rf"^\s*FAIL\s+(?:\|[^|]+\|\s+)?(?P<at>{_JS_SRC}) > (?P<test>.+)$", whole=rf"^\s*FAIL\s+(?:\|[^|]+\|\s+)?({_JS_SRC}) \[ .* \]$"),
    FailFormat(
        "jest",
        test=r"^  ● (?!Console$|Test suite failed to run$)(.+)$",
        at=rf"^\s?FAIL\s+(?:\S+ )?({_JS_SRC})(?: \([\d.]+ m?s\))?$",
        at_fails=True,
        stop=r"^PASS |^Test Suites: ",
        whole=r"^  ● (Test suite failed to run)$",
    ),
    FailFormat("playwright", test=r"^\s+\d+\) (?P<test>(?:\[[^\]]+\] \u203a )?(?P<at>\S+?):\d+:\d+ \u203a .*?)[ ─=]*$"),
    FailFormat("gtest", test=r"^\[  FAILED  \] ([\w/]+\.[\w/]+)"),
    FailFormat(
        "ctest",
        test=r"^\s+\d+ - (.+?) \((?!Not Run)[^()]+\)",
        whole=r"^\s+\d+ - (.+?) \(Not Run\)",
        programs=True,
        start=r"^The following tests FAILED:",
        stop=r"^\S",
    ),
    FailFormat(
        "node",
        test=r"^✖ (.*?) \([\d.]+ms\)",
        at=r"^test at (?:file://)?(.+?):\d+:\d+$",
        start=r"failing tests:$",
        suite=r"^(\s*)▶ (.+)$",
        leaf=r"^(\s*)✖ (.*?) \([\d.]+ms\)",
    ),
    FailFormat(
        "tap",
        test=r"^\s*not ok \d+ (?:- )?(?!.*# (?:TODO|SKIP)\b)(.+)$",
        at=r"^\s*location: '(?:file://)?(.+?):\d+:\d+'$",
        at_follows=True,
        suite=r"^(\s*)# Subtest: (.+)$",
    ),
    # a parameter in the id may hold spaces: `test_x[a b]`
    FailFormat(PYTEST, test=r"^(?:FAILED[ \t]+(?!\()|ERROR (?=\S+\.py\b))(?P<test>(?P<at>[^\s:]+)(?:(?=\S*\[).*?\](?= - |$)|\S*))"),
    FailFormat("unittest", test=r"^(?:FAIL|ERROR):[ \t]+(\S+ \([\w.]+\).*|\S+)"),  # the rest of the line names a subtest
    FailFormat("plain", test=r"^FAIL[ \t]+([^\s/.]+)(?=\s|$)", whole=r"^FAIL[ \t]+(\S+)", repeats=True),
)
FILELESS_FORMATS = frozenset({"unittest", "plain"})  # they name a test but not where it lies: a Python test file stands in the lines around it
# a line that no format reads as a failed test, although it starts like one: a coverage floor that was missed
NO_TEST_RE = re.compile(r"(?i)\bcoverage\b.*(?:fail|not reached|not met|less than|threshold)")
INDENTED = r"^\S"  # details that end at the next line without an indent
# the details of failures that a format names (start, stop): the assertion and its trace. They say nothing about another fault, so they are not compared
DETAILS = (
    (r"^\s*--- FAIL: |^=== (?:RUN|NAME|CONT) ", rf"{INDENTED}|^\s*--- "),
    (r"^panic: ", r"^FAIL\t|^ok\s"),
    (r"^---- .+ stdout ----$", r"^failures:$|^---- "),
    (r"^\s*(?:stdout|stderr) ─+$|^-+ (?:STDOUT|STDERR):", r"^\s+(?:PASS|FAIL|Cancel\w*|Summary|TRY|SLOW|TIMEOUT|SIG[A-Z]+)\b|^[-─]{3,}$"),
    (rf"^\s*FAIL\s+(?:\|[^|]+\|\s+)?{_JS_SRC} (?:>|\[)", rf"^⎯+|^\s*FAIL\s+(?:\|[^|]+\|\s+)?{_JS_SRC} (?:>|\[)"),
    (r"^  ● ", rf"{INDENTED}|^  ● "),
    (r"^\s+\d+\) .* \u203a ", rf"{INDENTED}|^\s+\d+\) |^  \d+ (?:failed|flaky|passed|skipped|did not run)\b"),
    (r"^\[ RUN      \] ", r"^\[ "),
    (r"^✖ .* \([\d.]+ms\)$", INDENTED),
    (r"^\s*(?:not )?ok \d+\b", r"^\s*\.\.\.$|^\S"),
    (r"^=+ (?:FAILURES|ERRORS) =+$", r"^=+ .+ =+$"),
    (r"^(?:FAIL|ERROR): \S+ \([\w.]+\)", r"^={70}$|^Ran \d+ tests?\b"),
)
REPEATS = ((r"^Summary of all failing tests$", r"^Test Suites: "),)  # a part (start, stop) that prints failures a second time

NO_FILES = "node --test, no file"  # the empty run of a runner that got a file or a pattern that matches none
# how a run that exits 0 says that it held no test
EMPTY_RUNS = (  # (runner, regex of a line that says a part of the run held no test, regex of a line of a part that did)
    ("go test", r"^ok\s.*\[no tests to run\]$|^\?\s+\S+\s+\[no test files\]$|^\t\S+\t\tcoverage: 0\.0%", r"^ok\s(?!.*\[no tests to run\]$)|^\s*--- PASS: "),
    ("cargo test", r"^test result: ok\. 0 passed; 0 failed; 0 ignored;", r"^test result: ok\. (?!0 passed; 0 failed; 0 ignored;)"),
    ("ctest", r"^No tests were found!!!", r"^\s*\d+/\d+ Test\s+#\d+:"),
    ("googletest", r"^\[=+\] 0 tests from 0 test (?:suites|cases) ran", r"^\[       OK \] "),
    ("jest", r"^Tests:\s+(\d+) skipped, \1 total", r"^Tests:.*\bpassed\b"),
    ("vitest", r"^\s*Tests\s+(\d+) skipped \(\1\)", r"^\s*Tests\s.*\bpassed\b"),
    # node counts a file whose tests were all filtered out as one passed test with the name of the file
    ("node --test", rf"^✔ {_JS_SRC} \([\d.]+ms\)|^# Subtest: {_JS_SRC}$", rf"^\s*✔ (?!{_JS_SRC} \()|^\s*# Subtest: (?!{_JS_SRC}$)"),
    (NO_FILES, r"^[ℹ#] tests 0$", r"^[ℹ#] tests [1-9]"),
)
# a run that did not start, because it was given files or targets the runner does not take
NOT_STARTED_RE = re.compile(
    r"^(?:No test files found|No tests found), exiting with code 1|^Error: No tests found|^Could not find '|^error: no test target named|"
    r"^error: target `[^`]+` in package `[^`]+` requires the features",
    re.M,
)
# lines that say what a run did, not what it found: a passed test, a build step, a count of tests
PROGRESS_RES = tuple(
    re.compile(rx)
    for rx in (
        r"^ {2,9}(?:Compiling|Checking|Downloading|Downloaded|Updating|Locking|Finished|Fresh|Building|Blocking|Running|Doc-tests|Adding|Dirty|Scraping) ",
        r"^test .* \.\.\. (?:ok|ignored)\b|^running \d+ tests?$|^test result: ",
        r"^ok\s+\S+\s+(?:[\d.]+s|\(cached\))|^\?\s+\S+\s+\[no test files\]|^\s*--- (?:PASS|SKIP): |^=== (?:RUN|PAUSE|CONT|NAME) ",
        r"^\s*[✔✓√] |^[ℹ#] (?:tests|suites|pass|fail|cancelled|skipped|todo|duration_ms)\b|^\s*ok \d+\b|^\s*# Subtest: |^\s*\d+\.\.\d+$",
        r"^\[(?:       OK |  PASSED  |  SKIPPED |=+|-+| RUN      )\]|^\s*\d+/\d+ Test\s+#\d+: |^\s+Start\s+\d+: |^\d+% tests passed",
        r"^\s*(?:▶|\u276f|[×→]) |^✖ .* \([\d.]+ms\)$|^[ℹ#] (?:-+$|start of coverage|end of coverage|.*\|)|^TAP version |^\s*# Subtest: ",
        r"^FAIL$|^exit status \d+$|^coverage: [\d.]+% of statements|^\t\S+\t\tcoverage: |^test .* \.\.\. FAILED$|^\(node:\d+\) ExperimentalWarning",
        r"^error: \d+ targets? failed:$|^    `(?:-p|--)[^`]+`$|^warning: build failed, waiting",
        r"^=+ (?:test session starts|short test summary info|FAILURES|ERRORS|.*\b(?:passed|failed|errors?|skipped)\b.* in [\d.]+s.*) =+$",
        r"^(?:platform \S+ -- |rootdir: |configfile: |plugins: |cachedir: |collected \d+ items?|collecting |Using --randomly-seed=|=+$|-+$)",
        r"^\S+\.py [.FEsxX]+\s*(?:\[\s*\d+%\])?$|^\S+\.py::.* (?:PASSED|FAILED|SKIPPED|ERROR|XFAIL|XPASS)\b|^[.FEsxX]+\s*(?:\[\s*\d+%\])?$",
        r"^Ran \d+ tests? in |^FAILED \([a-z]+=|^\d+ (?:failed|passed)\b.* in [\d.]+s|^\d+ files?, \d+ failed|^\s+[\d.]+s \S+$",
        r"^(?:Name|File)\s.*\b(?:Cover|% Stmts)\b|^\S+\s+\d+\s+\d+(?:\s+\d+\s+\d+)?\s+\d+(?:\.\d+)?%|^[^|]+\|\s+[\d.]+ \|",
        r"^\[\s*\d+%\] (?:Built|Building|Linking)|^-- (?:Configuring|Generating|Build files)|^(?:Internal ctest|Test project |Errors while running CTest)",
        r"^Output from these tests are in|^Use \"--rerun-failed|^Label Time Summary|^\[  FAILED  \] \d+ tests?|^\s*\d+ FAILED TESTS?$|^\[ RUN ",
        r"^⎯+(?![⎯]| Unhandled)|^ RUN  v|^\s+\d+ (?:passed|failed|skipped|flaky|did not run)\b|^Running \d+ tests? using|^\s+(?:\[[^\]]+\] )?\u203a ",
        r"^Ran all test suites|^Summary of all failing tests$|^npm (?:error|ERR!) (?:Lifecycle|code|path|workspace|location|command|A complete log|\S*_logs)\b",
        r"/_logs/\S+$",
        r"^\s+(?:Starting \d|Nextest run|Summary \[|Cancel\w+ |PASS \[)|^─+$|^error: test run failed$|^note: run with `RUST_BACKTRACE",
        r"^PASS\b|^\s*Test (?:Files|Suites)\b|^\s*Tests:?\s+\d|^Total Test time|^Snapshots:?\s|^\s*(?:Time|Duration|Start at):?\s",
    )
)
# a run that ended before all its tests ran: what it did not run may hide a new failure. (line that shows it, line that says it ran on, the reason)
INCOMPLETE_RUNS = (
    (r"^error: (?:doc)?test failed, to rerun pass ", r"^error: \d+ targets? failed:", "cargo stopped at its first red target (`--no-fail-fast` runs them all)"),
    (r"^panic: ", "", "a panic ended a package before its other tests"),
    (r"^!+ (?:stopping after \d+ failures?|.*errors? during collection) !+$", "", "pytest stopped before its other tests"),
)
