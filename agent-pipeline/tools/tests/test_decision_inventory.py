"""Format guard for the decision inventory fragments in docs/inventory/decision-inputs."""

import re
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path

from decision_cites import _UNESCAPED_PIPE, HEADER, _cells, _is_repo_file, _symbol_defined, line_problem

REPO_ROOT = Path(__file__).resolve().parents[3]
SUPPORT = Path(__file__).resolve().with_name("decision_cites.py")
FOLDER_RELATIVE = "docs/inventory/decision-inputs"
FOLDER = REPO_ROOT / FOLDER_RELATIVE
KINDS = ("regex", "string", "order")
STATUSES = ("open", "converted", "keep")
PHASES = ("02-event-cause", "03-fix-origin", "04-task-covers", "05-event-links", "06-report-marks")
NO_PHASE = "-"
# modules each phase names; a row whose module the phase does not name is a gap (listed in GAPS_FILE)
PHASE_MODULES = {
    "02-event-cause": "cli_orch cli_orch_verdicts e1 steps_history steps_env steps_gate steps_review steps_dispatch briefs routing_log verdicts triggers",
    "03-fix-origin": "triggers cli_orch graph providers audit_phases phases phases_test gate_paths plan_files task_text steps_fields",
    "04-task-covers": "task_text configuration/planning plan_files cli_plan cli_plan_batch plan_check_publish audit_web_phases",
    "05-event-links": "cli_orch steps steps_review steps_dispatch steps_gate audit_phases phases_test briefs graph",
    "06-report-marks": "verdicts e1 steps_history steps_gate steps steps_review cli_orch cli_orch_retry provider_vibe plan_run plan_review phase_context triggers briefs",
}
REQUIRED_FRAGMENTS = (
    "runtime-event-cause.md",
    "runtime-fix-origin.md",
    "runtime-event-order.md",
    "runtime-report-marks.md",
    "runtime-gates-publish.md",
    "runtime-sessions.md",
    "runtime-tools.md",
    "lint-done-prose.md",
    "lint-plan-check.md",
    "lint-plan-other.md",
)
GAPS_FILE = "gaps.md"
FRAGMENT_PREFIXES = ("runtime-", "lint-")
NOT_FRAGMENTS = ("README.md", GAPS_FILE)
SCANNED = "Scanned:"
_SEPARATOR_CELL = re.compile(r":?-+:?")
_KEEP_FIELD = re.compile(r"none: .+")


def _row_problems(name: str, cells: list[str], repo_root: Path, seen: set[tuple[str, ...]]) -> list[str]:
    path_cell, symbol, kind, _decides, field, phase, status = cells
    where = f"{name}: {path_cell} {symbol}"
    problems: list[str] = []
    if kind not in KINDS:
        problems.append(f"{where}: kind {kind!r} is not one of {', '.join(KINDS)}")
    if status not in STATUSES:
        problems.append(f"{where}: status {status!r} is not one of {', '.join(STATUSES)}")
    if status == "keep":
        if phase != NO_PHASE:
            problems.append(f"{where}: keep row phase must be a dash, not {phase!r}")
        if not _KEEP_FIELD.fullmatch(field):
            problems.append(f"{where}: keep row needs `none: <reason>` in field")
    elif phase not in PHASES:
        problems.append(f"{where}: {status} row needs a phase from {', '.join(PHASES)}, not {phase!r}")
    rel, colon, _line = path_cell.rpartition(":")
    if not colon or not rel:
        problems.append(f"{where}: path:line cell has no path before the colon")
        rel = ""
    key = (rel, symbol, kind, phase)
    if key in seen:
        problems.append(f"{where}: row key {key} appears twice")
    seen.add(key)
    if status in ("open", "keep") and rel:
        if not _is_repo_file(rel, repo_root):
            problems.append(f"{where}: path {rel} is absent or outside the repo")
        elif not _symbol_defined(repo_root / rel, symbol):
            problems.append(f"{where}: symbol {symbol!r} is not defined in {rel}")
    cite = line_problem(cells, repo_root)
    if cite is not None:
        problems.append(f"{name}: {cite}")
    return problems


def _bare_rows(lines: list[str]) -> Iterator[str]:
    """Lines that continue a table without a leading pipe; GFM renders them as rows."""
    in_table = False
    for line in (raw.strip() for raw in lines):
        if line.startswith("|"):
            in_table = True
        elif not line or line.startswith(SCANNED):
            in_table = False
        elif in_table and _UNESCAPED_PIPE.search(line):
            yield line


def _fragment_problems(name: str, text: str, repo_root: Path, seen: set[tuple[str, ...]]) -> list[str]:
    lines = text.splitlines()
    table = [line for line in lines if line.strip().startswith("|")]
    problems: list[str] = []
    if not table or _cells(table[0]) != HEADER:
        problems.append(f"{name}: first table line is not the header | {' | '.join(HEADER)} |")
    if len(table) < 2 or not all(_SEPARATOR_CELL.fullmatch(c) for c in _cells(table[1])):
        problems.append(f"{name}: header has no separator line")
    scanned = [line.strip() for line in lines if line.strip().startswith(SCANNED)]
    if not scanned:
        problems.append(f"{name}: no {SCANNED} line")
    for line in scanned:
        paths = [p.strip() for p in line[len(SCANNED) :].split(",") if p.strip()]
        if not paths:
            problems.append(f"{name}: {SCANNED} line names no path")
        for scanned_path in paths:
            if not _is_repo_file(scanned_path, repo_root):
                problems.append(f"{name}: scanned file {scanned_path} is absent or outside the repo")
    problems.extend(f"{name}: table row has no leading pipe: {line}" for line in _bare_rows(lines))
    for line in table[2:]:
        cells = _cells(line)
        if len(cells) != len(HEADER):
            problems.append(f"{name}: row has {len(cells)} cells, not {len(HEADER)}: {line.strip()}")
            continue
        problems.extend(_row_problems(name, cells, repo_root, seen))
    return problems


def check_folder(folder: Path, repo_root: Path) -> list[str]:
    """Return every format problem of the fragments in folder; README and gaps files are not fragments."""
    problems: list[str] = []
    seen: set[tuple[str, ...]] = set()
    for fragment in sorted(folder.glob("*.md")):
        if fragment.name in NOT_FRAGMENTS:
            continue
        if not fragment.name.startswith(FRAGMENT_PREFIXES):
            problems.append(f"{fragment.name}: fragment name must start with runtime- or lint-")
        text = fragment.read_text(encoding="utf-8")
        problems.extend(_fragment_problems(fragment.name, text, repo_root, seen))
    return problems


def _open_rows(folder: Path) -> list[list[str]]:
    """Cells of every open row of the fragments in folder, in file then row order."""
    rows: list[list[str]] = []
    for fragment in sorted(folder.glob("*.md")):
        if fragment.name in NOT_FRAGMENTS:
            continue
        for line in fragment.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("|"):
                cells = _cells(line)
                if len(cells) == len(HEADER) and cells[6] == "open":
                    rows.append(cells)
    return rows


def _module_key(path: str) -> str:
    """Module name a phase names: the file stem, or configuration/<stem> for a configuration module."""
    file = Path(path)
    return f"{file.parent.name}/{file.stem}" if file.parent.name == "configuration" else file.stem


def render_gaps(folder: Path) -> str:
    """The gap list: per phase, each open row whose module the phase does not name, or none."""
    lines = ["# Gap list", ""]
    for phase in PHASES:
        named = PHASE_MODULES[phase].split()
        lines.append(f"## {phase}")
        gaps = [
            f"- {cells[0].rpartition(':')[0]} {cells[1]}: add {_module_key(cells[0].rpartition(':')[0])} to {phase}"
            for cells in _open_rows(folder)
            if cells[5] == phase and _module_key(cells[0].rpartition(":")[0]) not in named
        ]
        lines.extend(gaps or ["none"])
        lines.append("")
    return "\n".join(lines)


HEADER_LINE = "| " + " | ".join(HEADER) + " |"
SEPARATOR_LINE = "|---|---|---|---|---|---|---|"


def _row(
    path: str = "src/mod.py:1",
    symbol: str = "dispatch",
    kind: str = "regex",
    decides: str = "route",
    field: str = "report text",
    phase: str = "02-event-cause",
    status: str = "open",
) -> str:
    return f"| {path} | {symbol} | {kind} | {decides} | {field} | {phase} | {status} |"


class DecisionInventoryFormatTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.folder = self.repo / FOLDER_RELATIVE
        self.folder.mkdir(parents=True)
        (self.repo / "src").mkdir()
        (self.repo / "src" / "mod.py").write_text(
            "RETRY_LIMIT = 3\n\nclass Router:\n    def route(self):\n        return 'retry'\n\ndef dispatch():\n    return None\n",
            encoding="utf-8",
        )
        (self.repo / "notes.txt").write_text("the plan marks the retry word\n", encoding="utf-8")

    def _write(self, name: str, rows: list[str], scanned: str = "Scanned: src/mod.py") -> None:
        lines = ["# fragment", "", HEADER_LINE, SEPARATOR_LINE, *rows, ""]
        if scanned:
            lines.append(scanned)
        (self.folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _problems(self) -> list[str]:
        return check_folder(self.folder, self.repo)

    def test_valid_fragment_passes(self) -> None:
        self._write(
            "runtime-event-cause.md",
            [
                _row(path="src/mod.py:7"),
                _row(path="src/mod.py:5", symbol="Router.route", kind="string", phase="03-fix-origin"),
                _row(decides="a \\| b", symbol="RETRY_LIMIT", kind="order", phase="05-event-links"),
                _row(symbol="RETRY_LIMIT", kind="string", phase="-", field="none: latest event of a task", status="keep"),
                _row(path="src/gone.py:9", symbol="nope", phase="06-report-marks", status="converted"),
            ],
            scanned="Scanned: src/mod.py, notes.txt",
        )
        self.assertEqual(self._problems(), [])

    def test_name_outside_runtime_and_lint_fails(self) -> None:
        self._write("notes-x.md", [_row()])
        self.assertTrue(any("runtime- or lint-" in p for p in self._problems()))

    def test_wrong_header_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row()])
        text = (self.folder / "runtime-event-cause.md").read_text(encoding="utf-8")
        (self.folder / "runtime-event-cause.md").write_text(text.replace("| path:line |", "| path |", 1), encoding="utf-8")
        self.assertTrue(any("first table line is not the header" in p for p in self._problems()))

    def test_column_count_fails(self) -> None:
        self._write("runtime-event-cause.md", ["| src/mod.py:1 | dispatch | regex | route | report text | 02-event-cause |"])
        self.assertTrue(any("row has 6 cells" in p for p in self._problems()))

    def test_bad_kind_status_and_phase_fail(self) -> None:
        cases = {
            "kind": (_row(kind="glob"), "kind 'glob' is not one of"),
            "status": (_row(status="done"), "status 'done' is not one of"),
            "phase": (_row(phase="07-other"), "open row needs a phase from"),
        }
        for label, (row, message) in cases.items():
            with self.subTest(label=label):
                self._write("runtime-event-cause.md", [row])
                self.assertTrue(any(message in p for p in self._problems()))
                (self.folder / "runtime-event-cause.md").unlink()

    def test_keep_row_with_phase_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row(phase="02-event-cause", field="none: x", status="keep")])
        self.assertTrue(any("keep row phase must be a dash" in p for p in self._problems()))

    def test_keep_row_missing_symbol_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row(symbol="vanished", phase="-", field="none: x", status="keep")])
        self.assertTrue(any("symbol 'vanished' is not defined" in p for p in self._problems()))

    def test_converted_row_with_dash_phase_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row(phase="-", status="converted")])
        self.assertTrue(any("converted row needs a phase" in p for p in self._problems()))

    def test_path_outside_repo_fails(self) -> None:
        (self.repo.parent / "outside.py").write_text("def escaped():\n    return None\n", encoding="utf-8")
        self._write("runtime-event-cause.md", [_row(path="../outside.py:1", symbol="escaped")])
        self.assertTrue(any("path ../outside.py is absent or outside the repo" in p for p in self._problems()))

    def test_symbol_bound_by_unpacking_or_top_level_if_passes(self) -> None:
        (self.repo / "src" / "bound.py").write_text("if True:\n    LEFT = 1\nA, B = 1, 2\n", encoding="utf-8")
        self._write(
            "runtime-event-cause.md",
            [
                _row(path="src/bound.py:2", symbol="LEFT"),
                _row(path="src/bound.py:3", symbol="B", phase="03-fix-origin"),
            ],
        )
        self.assertEqual(self._problems(), [])

    def test_scanned_line_without_path_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row()], scanned="Scanned:")
        self.assertTrue(any("names no path" in p for p in self._problems()))

    def test_open_row_without_later_phase_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row(phase="-")])
        self.assertTrue(any("open row needs a phase" in p for p in self._problems()))

    def test_keep_row_without_reason_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row(phase="-", field="report text", status="keep")])
        self.assertTrue(any("keep row needs `none: <reason>`" in p for p in self._problems()))

    def test_duplicate_row_key_fails_across_fragments(self) -> None:
        self._write("runtime-event-cause.md", [_row()])
        self._write("lint-done-prose.md", [_row()])
        self.assertTrue(any("appears twice" in p for p in self._problems()))

    def test_missing_scanned_line_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row()], scanned="")
        self.assertTrue(any("no Scanned: line" in p for p in self._problems()))

    def test_absent_scanned_file_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row()], scanned="Scanned: src/gone.py")
        self.assertTrue(any("scanned file src/gone.py is absent" in p for p in self._problems()))

    def test_scanned_file_outside_repo_fails(self) -> None:
        outside = self.repo.parent / "outside.py"
        outside.write_text("x = 1\n", encoding="utf-8")
        for path in ("../outside.py", str(outside), str(self.repo / "src" / "mod.py")):
            with self.subTest(path=path):
                self._write("runtime-event-cause.md", [_row()], scanned=f"Scanned: {path}")
                self.assertTrue(any(f"scanned file {path} is absent or outside" in p for p in self._problems()))

    def test_row_without_leading_pipe_fails(self) -> None:
        bare = _row(kind="glob").removeprefix("| ")
        self._write("runtime-event-cause.md", [_row(), bare])
        self.assertTrue(any("no leading pipe" in p for p in self._problems()))

    def test_empty_symbol_in_other_file_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row(path="notes.txt:1", symbol="")])
        self.assertTrue(any("symbol '' is not defined" in p for p in self._problems()))

    def test_symbol_starting_with_non_word_character_passes(self) -> None:
        (self.repo / "run.sh").write_text("tool --flag\n", encoding="utf-8")
        self._write("runtime-event-cause.md", [_row(path="run.sh:1", symbol="--flag")], scanned="Scanned: run.sh")
        self.assertEqual(self._problems(), [])

    def test_absent_path_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row(path="src/gone.py:3")])
        self.assertTrue(any("path src/gone.py is absent" in p for p in self._problems()))

    def test_missing_python_symbol_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row(symbol="vanished")])
        self.assertTrue(any("symbol 'vanished' is not defined" in p for p in self._problems()))

    def test_missing_word_in_other_file_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row(path="notes.txt:1", symbol="absentword")])
        self.assertTrue(any("symbol 'absentword' is not defined" in p for p in self._problems()))

    def test_dotted_class_member_passes_and_missing_member_fails(self) -> None:
        self._write("runtime-event-cause.md", [_row(path="src/mod.py:4", symbol="Router.route")])
        self.assertEqual(self._problems(), [])
        self._write("runtime-event-cause.md", [_row(symbol="Router.missing")])
        self.assertTrue(any("symbol 'Router.missing'" in p for p in self._problems()))

    def test_converted_row_skips_path_and_symbol(self) -> None:
        self._write("runtime-event-cause.md", [_row(path="src/gone.py:1", symbol="nope", status="converted")])
        self.assertEqual(self._problems(), [])

    def test_readme_and_gaps_are_not_fragments(self) -> None:
        (self.folder / "README.md").write_text("no table here\n", encoding="utf-8")
        (self.folder / "gaps.md").write_text("gap prose\n", encoding="utf-8")
        self.assertEqual(self._problems(), [])

    def test_repository_fragments_pass(self) -> None:
        self.assertEqual(check_folder(FOLDER, REPO_ROOT), [])

    def test_repository_fragments_have_no_open_row(self) -> None:
        self.assertEqual(_open_rows(FOLDER), [])

    def test_open_row_is_returned_and_converted_row_is_not(self) -> None:
        self._write("runtime-event-cause.md", [_row(), _row(path="src/mod.py:5", symbol="Router.route", phase="03-fix-origin", status="converted")])
        self.assertEqual(_open_rows(self.folder), [_cells(_row())])

    def test_required_fragments_and_gap_list_exist(self) -> None:
        missing = [name for name in (*REQUIRED_FRAGMENTS, GAPS_FILE) if not (FOLDER / name).is_file()]
        self.assertEqual(missing, [])

    def test_gap_list_matches_open_rows(self) -> None:
        self.assertEqual((FOLDER / GAPS_FILE).read_text(encoding="utf-8"), render_gaps(FOLDER))

    def test_gap_list_names_a_phase_for_each_gap(self) -> None:
        self._write("runtime-event-cause.md", [_row(phase="02-event-cause", path="src/mod.py:1", symbol="dispatch")])
        gaps = render_gaps(self.folder).splitlines()
        self.assertIn("- src/mod.py dispatch: add mod to 02-event-cause", gaps)
        self.assertIn("## 06-report-marks", gaps)

    def _run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-I", str(SUPPORT), *args], cwd=self.repo, capture_output=True, text=True, check=False)

    def test_cite_inside_body_passes(self) -> None:
        self.assertIsNone(line_problem(_cells(_row(path="src/mod.py:5", symbol="Router.route")), self.repo))

    def test_cite_on_decorator_passes(self) -> None:
        (self.repo / "src" / "deco.py").write_text("@staticmethod\ndef pick():\n    return 1\n", encoding="utf-8")
        self.assertIsNone(line_problem(_cells(_row(path="src/deco.py:1", symbol="pick")), self.repo))

    def test_cite_above_span_fails_and_names_span_and_repoint(self) -> None:
        problem = line_problem(_cells(_row(path="src/mod.py:2", symbol="Router.route")), self.repo) or ""
        self.assertIn("outside the span of Router.route (lines 4-5)", problem)
        self.assertIn("decision_cites.py --fix FRAGMENT", problem)

    def test_cite_below_span_fails(self) -> None:
        problem = line_problem(_cells(_row(path="src/mod.py:7", symbol="Router.route")), self.repo) or ""
        self.assertIn("outside the span of Router.route (lines 4-5)", problem)

    def test_cite_non_numeric_fails(self) -> None:
        problem = line_problem(_cells(_row(path="src/mod.py:abc", symbol="Router.route")), self.repo) or ""
        self.assertIn("is not a line number", problem)

    def test_non_python_cite_must_hold_the_symbol_word(self) -> None:
        self.assertIsNone(line_problem(_cells(_row(path="notes.txt:1", symbol="retry")), self.repo))
        problem = line_problem(_cells(_row(path="notes.txt:1", symbol="absentword")), self.repo) or ""
        self.assertIn("does not hold the symbol absentword", problem)

    def test_converted_row_is_not_line_checked(self) -> None:
        self.assertIsNone(line_problem(_cells(_row(path="src/mod.py:99", symbol="Router.route", status="converted")), self.repo))

    def test_check_folder_fails_wrong_line_cite(self) -> None:
        self._write("runtime-event-cause.md", [_row(path="src/mod.py:2", symbol="Router.route")])
        self.assertTrue(any("line 2 is outside the span of Router.route" in p for p in self._problems()))

    def test_check_folder_passes_inside_body_cite(self) -> None:
        self._write("runtime-event-cause.md", [_row(path="src/mod.py:5", symbol="Router.route")])
        self.assertEqual(self._problems(), [])

    def test_check_folder_passes_converted_row_with_wrong_cite(self) -> None:
        self._write("runtime-event-cause.md", [_row(path="src/mod.py:2", symbol="Router.route", status="converted")])
        self.assertEqual(self._problems(), [])

    def test_check_lists_cite_problem_and_exits_nonzero(self) -> None:
        self._write(
            "runtime-event-cause.md",
            [_row(path="src/mod.py:2", symbol="Router.route"), _row(path="src/mod.py:5", symbol="Router.route", phase="03-fix-origin")],
        )
        result = self._run_cli(str(self.folder / "runtime-event-cause.md"))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(result.stdout.splitlines()), 1)
        self.assertIn("outside the span of Router.route", result.stdout)

    def test_fix_repoints_first_cell_only_and_second_run_changes_nothing(self) -> None:
        self._write(
            "runtime-event-cause.md",
            [
                _row(path="src/mod.py:2", symbol="Router.route", decides="see src/mod.py:99"),
                _row(path="src/mod.py:5", symbol="Router.route", phase="03-fix-origin"),
                _row(path="src/gone.py:1", symbol="nope", phase="06-report-marks", status="converted"),
            ],
        )
        fragment = self.folder / "runtime-event-cause.md"
        before = fragment.read_text(encoding="utf-8")
        first = self._run_cli("--fix", str(fragment))
        self.assertEqual(first.returncode, 0, first.stdout)
        expected = before.replace("| src/mod.py:2 | Router.route", "| src/mod.py:4 | Router.route", 1)
        self.assertEqual(fragment.read_text(encoding="utf-8"), expected)
        second = self._run_cli("--fix", str(fragment))
        self.assertEqual((second.returncode, second.stdout), (0, ""))
        self.assertEqual(fragment.read_text(encoding="utf-8"), expected)
