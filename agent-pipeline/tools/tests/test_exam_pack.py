"""The pack of an entry (exam_pack) and its triage facts, built from a small stage in a real repo; the code lookups are injected."""

import argparse
import contextlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import exam_code, exam_pack, exam_triage
from pipeline.configuration import project
from pipeline.configuration.exam_batches import EXAM_FUNCTION_MAX_LINES, EXAM_LEFT_OUT_NAMES, EXAM_LOOKUP_ENTRY_S, EXAM_WIDE_CONTEXT, TRIAGE_DEEP_LINES
from pipeline.exam_pack import Piece, Rank, assemble
from pipeline.exam_tasks import EntryTask, Patch
from tests.support.entry_stage import L7, L8
from tests.support.tmpdirs import tracked_mkdtemp

OLD = "".join(f"line {n} of the file\n" for n in range(1, 81))
CODE = {  # file: (base, branch); one file per language, the same change in each
    "store.py": (
        "def save(rows):\n    return rows[:1]\n\n\ndef load():\n    return 1\n",
        "def save(rows):\n    return list(rows)\n\n\ndef load():\n    return 1\n",
    ),
    "web/app.ts": (
        "export function save(rows: Row[]) {\n  return rows.slice(0, 1);\n}\nexport function load() {\n  return 1;\n}\n",
        "export function save(rows: Row[]) {\n  return rows.slice();\n}\nexport function load() {\n  return 1;\n}\n",
    ),
    "src/lib.rs": (
        "fn save(r: Rows) -> Rows {\n    first(r)\n}\nfn load() -> u8 {\n    1\n}\n",
        "fn save(r: Rows) -> Rows {\n    all_of(r)\n}\nfn load() -> u8 {\n    1\n}\n",
    ),
    "cmd/main.go": (
        "func save(r Rows) Rows {\n\treturn r[:1]\n}\nfunc load() int {\n\treturn 1\n}\n",
        "func save(r Rows) Rows {\n\treturn r.all()\n}\nfunc load() int {\n\treturn 1\n}\n",
    ),
    "rules.xyz": (OLD, OLD.replace("line 40 of", "row 40 of")),
}


def outline(_root, _nav, command, path, *_):
    """`lp nav` of a project that knows every file but rules.xyz: save starts at line 1, load where its text says; store.py calls save elsewhere."""
    if path == "rules.xyz":
        return ""
    if command == "refs":
        return f"{path}:1:5  def save\ncaller.py:2:1  save(rows)\ntests/test_store.py:3:1  save([1])\n"
    text = CODE[path][1].splitlines()
    return f"1:1  function save\n{next(n for n, line in enumerate(text, 1) if 'load' in line)}:1  function load\n"


FUNCTIONS = "## Changed functions as the branch has them now"


class PackStage(unittest.TestCase):
    """Entry L7 with task-1 and L8 with task-2, each with its own patch."""

    def git(self, *args):
        done = subprocess.run(["git", "-C", str(self.d), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True, text=True)
        return done.stdout

    def put(self, name, text):
        path = self.d / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def setUp(self):
        self.d = Path(tracked_mkdtemp()).resolve()
        self.git("init", "-q", "-b", "stage/s")
        self.put(".gitignore", ".work/\n")
        for name, (old, _) in CODE.items():
            self.put(name, old)
        self.put("caller.py", "from store import save\nsave(rows)\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        base = self.git("rev-parse", "HEAD").strip()
        for name, (_, new) in CODE.items():
            self.put(name, new)
        self.put("tests/test_store.py", "def test_all_rows():\n    assert save([1]) == [1]\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "change")
        self.stage = self.d / ".work" / "s"
        self.put(".work/s/feedback/entries.md", f"{L7}\n{L8}\n")
        self.put(".work/s/TASKS.md", "## Tasks\n- task-1 rows - review: task\n- task-2 total - review: task\n")
        self.put(".work/s/base.txt", base)
        self.put(".work/s/task-1.md", "# task-1: rows\nEntry: L7\n\nDone: a cut run keeps every row\n")
        self.put(".work/s/task-2.md", "# task-2: total\nEntry: L8\n\nDone: the total counts each row\n")
        self.put(".work/s/patches/task-1.patch", self.git("diff", base, "HEAD", "--", "store.py", "web", "src", "cmd", "rules.xyz", "tests"))
        self.put(".work/s/patches/task-2.patch", "")
        self.put(".work/s/reports/report-a2.md", "VERDICT: PASS\n- mutation: slice put back, test_all_rows goes red\n")
        event = {"ev": "report", "id": "a2", "task": "task-1", "role": "reviewer", "verdict": "PASS", "file": str(self.stage / "reports" / "report-a2.md")}
        self.put(".work/s/orch.jsonl", json.dumps(event) + "\n")
        self.a = argparse.Namespace(dir=str(self.d), stage="s")
        self.cfg = {**project(str(self.d)), "branch_work": "stage/s"}

    def packs(self, ask=outline):
        record = exam_pack.write_packs(self.a, self.cfg, ["L7", "L8"], ask)
        return record, Path(exam_pack.pack_path(self.a, "L7")).read_text(encoding="utf-8"), Path(exam_pack.pack_path(self.a, "L8")).read_text(encoding="utf-8")


class BuildTest(PackStage):
    def test_it_holds_the_line_the_criteria_the_hunks_the_test_and_the_mutation_check_of_its_own_tasks(self):
        _, one, two = self.packs()
        for text in (L7, "task-1: a cut run keeps every row", "+    return list(rows)", "+def test_all_rows():", "slice put back, test_all_rows goes red"):
            self.assertIn(text, one)
            self.assertNotIn(text, two)
        self.assertIn(L8, two)
        self.assertNotIn(L8, one)

    def test_it_holds_the_changed_function_and_its_callers_in_every_language(self):
        _, one, _ = self.packs()
        for name, text in (("store.py", "return list(rows)"), ("web/app.ts", "return rows.slice();"), ("src/lib.rs", "all_of(r)"), ("cmd/main.go", "r.all()")):
            with self.subTest(name):
                section = one.split(FUNCTIONS)[1].split("## Who calls them")[0]
                own = section.split(f"{name}:1-")[1].split("```")[1]
                self.assertIn(text, own)
                self.assertNotIn("load", own)
        calls = one.split("## Who calls them")[1]
        self.assertIn("caller.py:2\nfrom store import save\nsave(rows)", calls)
        self.assertIn("1 use(s) in tests", calls)

    def test_a_file_without_an_outline_shows_its_hunk_with_more_context(self):
        _, one, _ = self.packs()
        self.assertIn("+row 40 of the file", one)
        self.assertIn(f" line {40 - EXAM_WIDE_CONTEXT} of the file", one)
        self.assertNotIn(f"\n line {40 - EXAM_WIDE_CONTEXT - 1} of the file", one)

    def test_a_repo_without_any_index_still_gives_every_hunk(self):
        _, one, _ = self.packs(lambda *_: "")
        for text in ("+    return list(rows)", "+  return rows.slice();", "+    all_of(r)", "+\treturn r.all()", "+row 40 of the file"):
            self.assertIn(text, one)
        self.assertNotIn(FUNCTIONS, one)

    def test_on_another_commit_the_pack_keeps_to_the_patches(self):
        """The checkout is not at the branch: its files would show other code than the one to judge."""
        self.git("checkout", "-q", "-b", "other", "HEAD~1")
        _, one, _ = self.packs()
        self.assertIn("+    return list(rows)", one)
        self.assertNotIn(FUNCTIONS, one)

    def change(self, task, name, text):
        """Commits TEXT as file NAME and keeps the change as a patch of TASK."""
        self.put(name, text)
        self.put(f".work/s/patches/{task}.patch", self.git("diff", "HEAD", "--", name))
        self.git("commit", "-qam", task)

    def test_a_function_that_a_task_of_another_entry_changed_later_has_its_text_of_now(self):
        for name, text, wrote in (
            ("rewritten", "def save(rows):\n    return sorted(rows, key=by_total)\n\n\ndef load():\n    return 1\n", "return sorted(rows, key=by_total)"),
            ("added to", "def save(rows):\n    count_the_total(rows)\n    return list(rows)\n\n\ndef load():\n    return 1\n", "count_the_total(rows)"),
        ):
            with self.subTest(name):
                self.change("task-2", "store.py", text)
                own = self.packs()[1].split(FUNCTIONS)[1].split("store.py:1-")[1].split("```")
                self.assertIn(wrote, own[1])
                self.assertIn("Also changed by task-2 (L8): this is the text with all changes.", own[0])
                self.change("task-2", "store.py", CODE["store.py"][1])

    def test_a_very_long_function_shows_the_lines_around_the_change(self):
        rows = [f"    step_number_{n}(rows)" for n in range(EXAM_FUNCTION_MAX_LINES * 3)]
        self.put("store.py", "\n".join(["def save(rows):", *rows, "def load():", "    return 1\n"]))
        self.git("commit", "-qam", "long")
        rows[150] = "    the_changed_call(rows)"
        self.change("task-1", "store.py", "\n".join(["def save(rows):", *rows, "def load():", "    return 1\n"]))
        own = self.packs(lambda *args: "1:1  function save\n" if args[2:4] == ("outline", "store.py") else "")[1]
        own = own.split(FUNCTIONS)[1].split("store.py:1-")[1].split("```")[1]
        for text in ("def save(rows):", "step_number_149(rows)", "the_changed_call(rows)", " lines]"):
            self.assertIn(text, own)
        self.assertNotIn("step_number_75(", own)
        self.assertLess(len(own.splitlines()), EXAM_FUNCTION_MAX_LINES)

    def test_the_record_names_the_head_the_files_and_the_length(self):
        record, one, two = self.packs()
        self.assertEqual({row["head"] for row in record.values()}, {self.git("rev-parse", "HEAD").strip()})
        self.assertEqual((record["L7"]["chars"], record["L8"]["chars"]), (len(one), len(two)))
        self.assertEqual((record["L7"]["files"], record["L8"]["files"]), (sorted([*CODE, "tests/test_store.py"]), []))
        self.assertEqual(record["L7"]["functions"], ["save"])
        self.assertEqual(exam_pack.read_packs(str(self.stage)), record)

    def test_the_command_writes_them_without_a_model(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(exam_pack.main(["--dir", str(self.d), "--stage", "s", "L8"]), 0)
        self.assertTrue(out.getvalue().startswith("VERDICT: DONE\nL8: "))

    def test_a_slow_entry_leaves_the_next_one_its_lookups(self):
        self.put(".work/s/patches/task-2.patch", self.git("diff", "HEAD~1", "HEAD", "--", "store.py"))
        now, asked = [0.0], []

        def slow(*args):
            asked.append(args)
            now[0] += EXAM_LOOKUP_ENTRY_S
            return outline(*args)

        exam_pack.write_packs(self.a, self.cfg, ["L7", "L8"], slow, lambda: now[0])
        self.assertEqual(len(asked), 2)  # the first lookup of each entry; the time of each is then up

    def test_after_the_deadline_nothing_is_looked_up(self):
        now = [0.0]
        ask = exam_code.Until(10, lambda *_: "x", lambda: now[0])
        self.assertEqual(ask("nav"), "x")
        now[0] = 10
        self.assertEqual(ask("nav"), "")


class CapTest(unittest.TestCase):
    def test_a_capped_pack_keeps_whole_pieces_and_names_what_it_left_out(self):
        text = assemble([Piece("A", "one", "x" * 50), Piece("B", "the big one", "y" * 500), Piece("B", "three", "z" * 50)], 200)
        self.assertIn("x" * 50, text)
        self.assertIn("## B\n" + "z" * 50, text)
        self.assertNotIn("y", text.split("## Left out")[0])
        self.assertIn("the big one (500 characters)", text)
        self.assertLessEqual(len(text.split("\n## Left out")[0]), 200)

    def test_callers_and_tests_stay_before_whole_functions(self):
        pieces = [
            Piece("Code", "hunk", "h" * 50),
            Piece("Code", "function", "f" * 50, Rank.FUNCTIONS),
            Piece("Calls", "caller", "c" * 50, Rank.CALLERS),
            Piece("Tests", "test", "t" * 50, Rank.TESTS),
        ]
        text = assemble(pieces, 190)
        for letter in "hct":
            self.assertIn(letter * 50, text)
        self.assertIn("function (50 characters)", text)
        self.assertNotIn("f" * 50, text)

    def test_of_a_piece_that_is_too_big_the_hunks_that_fit_stay(self):
        hunks = (
            Piece("Tests", "hunk 1", "a" * 90, Rank.TESTS),
            Piece("Tests", "hunk 2", "b" * 300, Rank.TESTS),
            Piece("Tests", "hunk 3", "c" * 50, Rank.TESTS),
        )
        text = assemble([Piece("Tests", "all", "a" * 440, Rank.TESTS, hunks)], 200)
        self.assertEqual(text.split("\n## Left out")[0], "## Tests\n" + "a" * 90 + "\n" + "c" * 50 + "\n")
        self.assertIn("hunk 2 (300 characters)", text)

    def test_an_uncapped_pack_has_no_such_section(self):
        self.assertEqual(assemble([Piece("A", "one", "x")], 200), "## A\nx\n")

    def test_the_list_of_what_was_left_out_is_capped_too(self):
        text = assemble([Piece("A", f"piece-{n}", "x" * 99) for n in range(EXAM_LEFT_OUT_NAMES + 5)], 50)
        self.assertEqual(text.count("piece-"), EXAM_LEFT_OUT_NAMES)
        self.assertIn("and 5 more", text)


class TriageTest(unittest.TestCase):
    def setUp(self):
        self.cfg = project(tracked_mkdtemp())

    def task(self, lines=3, done="C1: it holds", claims=None, test=False):
        body = "\n".join(["@@ -1 +1 @@", *(f"+line {n}" for n in range(lines))])
        patches = [Patch("", "a.py", f"diff --git a/a.py b/a.py\n{body}\n")]
        if test:
            patches.append(Patch("", "tests/test_a.py", f"diff --git a/tests/test_a.py b/tests/test_a.py\n{body}\n"))
        block = json.dumps({"verdict": "DONE", "claims": claims or {}})
        report = f"VERDICT: DONE\n\n```json status\n{block}\n```\n"
        return EntryTask("task-1", "", f"# task-1: t\n\nDone: {done}\n", tuple(patches), (report,), ())

    def row(self, *tasks, criteria=False, excused=False):
        return exam_triage.triage(self.cfg, tasks, criteria, excused)

    def test_a_small_task_with_a_test_for_its_criterion_is_light(self):
        row = self.row(self.task(claims={"C1": "tests/test_a.py::test_x"}))
        self.assertEqual((row["class"], row["facts"], row["changed_lines"]), ("light", [], 3))

    def test_each_fact_alone_makes_it_deep(self):
        proved = {"C1": "tests/test_a.py::test_x"}
        one = self.task(claims=proved)
        for name, row in (
            ("size", self.row(one, one)),
            ("size", self.row(self.task(TRIAGE_DEEP_LINES, claims=proved))),
            ("criteria changed", self.row(one, criteria=True)),
            ("excused behaviour", self.row(one, excused=True)),
            ("criterion without a test", self.row(self.task())),
            ("no task found", self.row()),
        ):
            with self.subTest(name):
                self.assertEqual((row["class"], row["facts"]), ("deep", [name]))

    def test_changed_tests_add_nothing_to_its_size(self):
        self.assertEqual(self.row(self.task(TRIAGE_DEEP_LINES - 1, claims={"C1": "t::x"}, test=True))["facts"], [])

    def test_a_done_text_without_labels_is_open_without_a_changed_test(self):
        self.assertEqual(self.row(self.task(done="it holds"))["unproved"], ["task-1/Done"])
        self.assertEqual(self.row(self.task(done="it holds", test=True))["unproved"], [])


if __name__ == "__main__":
    unittest.main()
