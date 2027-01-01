"""prepare_repo: pipeline-local files go into .git/info/exclude, once, in the repo and in nested repos (pipeline.json `nested_repo_excludes`)."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock as mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs_notes, prepare_repo
from pipeline.configuration import GITATTRIBUTES_FILE, PIPELINE_EXCLUDES, clear_cache
from pipeline.configuration.errors import ConfigError
from tests.repo_layout import pipeline_src

NESTED_EXCLUDES = ["materials/", "sources/*/pages/", "sources/*/photos/"]  # the owner's old values, set in pipeline.json by the tests that need them


def git(*a):
    subprocess.run(["git", *a], check=True, capture_output=True)


def lines(repo):
    with open(os.path.join(repo, ".git", "info", "exclude")) as fh:
        return fh.read().splitlines()


def ignore_lines(repo):
    with open(os.path.join(repo, ".gitignore")) as fh:
        return fh.read().splitlines()


class PrepareRepoTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.repo = os.path.join(t.name, "r")
        os.makedirs(os.path.join(self.repo, "course"))
        git("init", "-q", self.repo)
        git("init", "-q", os.path.join(self.repo, "course"))
        self.set_excludes(NESTED_EXCLUDES)

    def set_excludes(self, value):
        with open(os.path.join(self.repo, "pipeline.json"), "w") as fh:
            json.dump({"nested_repo_excludes": value} if value is not None else {}, fh)
        clear_cache()

    def test_adds_pipeline_files_once_and_keeps_existing_lines(self):
        with open(os.path.join(self.repo, ".git", "info", "exclude"), "a") as fh:
            fh.write("mine/\n")
        added = prepare_repo.prepare(self.repo)
        self.assertTrue(set(PIPELINE_EXCLUDES) <= set(lines(self.repo)))
        self.assertIn("mine/", lines(self.repo))
        self.assertTrue(added)
        before = lines(self.repo)
        self.assertEqual(prepare_repo.prepare(self.repo), [])  # idempotent
        self.assertEqual(lines(self.repo), before)

    def test_nested_repo_gets_configured_entries_only_there(self):
        prepare_repo.prepare(self.repo)
        course = os.path.join(self.repo, "course")
        self.assertTrue(set(NESTED_EXCLUDES) <= set(lines(course)))
        self.assertFalse(set(NESTED_EXCLUDES) & set(lines(self.repo)))
        self.assertTrue(set(NESTED_EXCLUDES) <= set(ignore_lines(course)))
        self.assertFalse(set(NESTED_EXCLUDES) & set(ignore_lines(self.repo)))

    def test_default_no_nested_entries(self):
        self.set_excludes(None)  # no pipeline.json key: the default [] writes nothing into nested repos
        prepare_repo.prepare(self.repo)
        course = os.path.join(self.repo, "course")
        self.assertFalse(set(NESTED_EXCLUDES) & set(lines(course)))
        self.assertFalse(os.path.exists(os.path.join(course, ".gitignore")))

    def test_file_without_trailing_newline(self):
        p = os.path.join(self.repo, ".git", "info", "exclude")
        with open(p, "w") as fh:
            fh.write("mine/")
        prepare_repo.prepare(self.repo)
        self.assertIn("mine/", lines(self.repo))

    def test_gitignore_created_when_absent(self):
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".gitignore")))
        prepare_repo.prepare(self.repo)
        self.assertTrue(set(PIPELINE_EXCLUDES) <= set(ignore_lines(self.repo)))

    def test_gitignore_appends_missing_entries_without_duplicates(self):
        with open(os.path.join(self.repo, ".gitignore"), "w") as fh:
            fh.write("build/\n" + PIPELINE_EXCLUDES[0] + "\n")
        added = prepare_repo.prepare(self.repo)
        got = ignore_lines(self.repo)
        self.assertEqual(got[:2], ["build/", PIPELINE_EXCLUDES[0]])  # old text kept, not moved
        self.assertEqual(got.count(PIPELINE_EXCLUDES[0]), 1)
        self.assertEqual(got[2], "")  # blank line before the block
        self.assertEqual(sorted(got[3:]), sorted(set(PIPELINE_EXCLUDES) - {PIPELINE_EXCLUDES[0]}))
        self.assertIn(".gitignore: " + PIPELINE_EXCLUDES[1], added)
        self.assertNotIn(".gitignore: " + PIPELINE_EXCLUDES[0], added)

    def test_gitignore_without_trailing_newline_gets_blank_line(self):
        with open(os.path.join(self.repo, ".gitignore"), "w") as fh:
            fh.write("build/")
        prepare_repo.prepare(self.repo)
        got = ignore_lines(self.repo)
        self.assertEqual(got[:2], ["build/", ""])
        self.assertTrue(set(PIPELINE_EXCLUDES) <= set(got))

    def test_second_run_reports_already_prepared(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            prepare_repo.main(["--dir", self.repo])
        self.assertIn("added: ", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            prepare_repo.main(["--dir", self.repo])
        self.assertEqual(out.getvalue().splitlines()[0], "already prepared")

    def test_not_a_repo_raises(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(RuntimeError):
            prepare_repo.prepare(d)


def write(repo, name, text):
    with open(os.path.join(repo, name), "w") as fh:
        fh.write(text)


def snapshot(repo):
    out = {}
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d != "objects"]
        for f in files:
            p = os.path.join(root, f)
            with open(p, "rb") as fh:
                out[p] = fh.read()
    return out


class PrepareExtrasTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.repo = os.path.join(t.name, "r")
        os.makedirs(self.repo)
        git("init", "-q", self.repo)
        clear_cache()

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            prepare_repo.main(["--dir", self.repo, *args])
        clear_cache()
        return out.getvalue()

    def test_dry_run_prints_and_writes_nothing(self):
        write(self.repo, "pyproject.toml", "")
        os.makedirs(os.path.join(self.repo, "docs"))
        before = snapshot(self.repo)
        text = self.run_main("--dry-run", "--add-worktrees")
        self.assertIn("would add:", text)
        self.assertIn(".gitignore: __pycache__/", text)
        self.assertIn("CLAUDE.md: ## Docs", text)
        self.assertIn('pipeline.json: "worktrees": true', text)
        self.assertEqual(snapshot(self.repo), before)

    def test_language_ignores_only_for_detected_languages_and_idempotent(self):
        write(self.repo, "package.json", "{}")
        write(self.repo, ".gitignore", "dist/\nmine\n")
        self.run_main()
        got = ignore_lines(self.repo)
        self.assertEqual(got[:2], ["dist/", "mine"])
        self.assertIn("node_modules/", got)
        self.assertEqual(got.count("dist/"), 1)
        self.assertNotIn("__pycache__/", got)
        self.assertNotIn("target/", got)
        before = snapshot(self.repo)
        self.assertEqual(self.run_main().splitlines()[0], "already prepared")
        self.assertEqual(snapshot(self.repo), before)

    def test_rust_and_python_markers(self):
        write(self.repo, "Cargo.toml", "")
        write(self.repo, "requirements.txt", "")
        self.run_main()
        self.assertTrue({"target/", "__pycache__/", "*.pyc", ".venv/"} <= set(ignore_lines(self.repo)))
        self.assertNotIn("node_modules/", ignore_lines(self.repo))

    def test_go_marker(self):
        write(self.repo, "go.mod", "module example.com/x\n")
        self.run_main()
        self.assertTrue({"*.test", "coverage.out"} <= set(ignore_lines(self.repo)))
        self.assertNotIn("target/", ignore_lines(self.repo))

    def test_python_repo_gets_cache_and_coverage_lines_once(self):
        write(self.repo, "pyproject.toml", "")
        write(self.repo, ".gitignore", "mine\n")
        self.run_main()
        got = ignore_lines(self.repo)
        self.assertEqual(got[0], "mine")
        for line in (".coverage", ".coverage.*", ".pytest_cache/", "__pycache__/", "*.pyc", ".venv/"):
            self.assertEqual(got.count(line), 1, line)
        before = snapshot(self.repo)
        self.assertEqual(self.run_main().splitlines()[0], "already prepared")
        self.assertEqual(snapshot(self.repo), before)

    def test_gitattributes_appended_once_idempotent(self):
        os.makedirs(os.path.join(self.repo, ".notes"))
        write(self.repo, os.path.join(".notes", "backlog.md"), "")
        write(self.repo, "CHANGELOG.md", "# log\n")
        self.run_main()
        with open(os.path.join(self.repo, GITATTRIBUTES_FILE)) as fh:
            got = fh.read().splitlines()
        self.assertEqual(got, [".notes/backlog.md merge=union", "CHANGELOG.md merge=union"])
        before = snapshot(self.repo)
        self.assertEqual(self.run_main().splitlines()[0], "already prepared")
        self.assertEqual(snapshot(self.repo), before)

    def test_gitattributes_not_created_without_files(self):
        self.run_main()
        self.assertFalse(os.path.exists(os.path.join(self.repo, GITATTRIBUTES_FILE)))

    def test_gitattributes_existing_file_kept(self):
        write(self.repo, "CHANGELOG.md", "# log\n")
        write(self.repo, GITATTRIBUTES_FILE, "CHANGELOG.md merge=ours\n")
        self.run_main()
        with open(os.path.join(self.repo, GITATTRIBUTES_FILE)) as fh:
            got = fh.read().splitlines()
        self.assertEqual(got, ["CHANGELOG.md merge=ours", "", ".notes/backlog.md merge=union"])  # the owner's line kept, no second CHANGELOG.md line

    def test_gitattributes_changelog_file_setting_names_the_line(self):
        write(self.repo, "pipeline.local.json", '{"changelog_file": "NEWS.md"}')
        clear_cache()
        write(self.repo, "NEWS.md", "# news\n")
        self.run_main()
        with open(os.path.join(self.repo, GITATTRIBUTES_FILE)) as fh:
            got = fh.read().splitlines()
        self.assertEqual(got, [".notes/backlog.md merge=union", "NEWS.md merge=union"])

    def test_docs_section_written_excluded_and_idempotent(self):
        os.makedirs(os.path.join(self.repo, "docs"))
        self.run_main()
        with open(os.path.join(self.repo, "CLAUDE.md")) as fh:
            self.assertIn("## Docs", fh.read())
        self.assertIn("CLAUDE.md", lines(self.repo))
        before = snapshot(self.repo)
        self.run_main()
        self.assertEqual(snapshot(self.repo), before)

    def test_no_docs_folder_no_claude_file(self):
        self.run_main()
        self.assertFalse(os.path.exists(os.path.join(self.repo, "CLAUDE.md")))

    def run_check(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = prepare_repo.main(["--dir", self.repo, "--check", *args])
        clear_cache()
        return rc, out.getvalue()

    def test_check_lists_missing_and_writes_nothing(self):
        write(self.repo, "pyproject.toml", "")
        write(self.repo, "pipeline.json", '{\n  "max_tasks": 3\n}\n')
        os.makedirs(os.path.join(self.repo, "docs"))
        before = snapshot(self.repo)
        rc, text = self.run_check()
        self.assertEqual(rc, 1)
        self.assertIn("missing: .gitignore: __pycache__/", text)
        self.assertIn("missing: CLAUDE.md: ## Docs", text)
        self.assertIn("report: pipeline.json: no `worktrees`", text)
        self.assertNotIn("ok", text.splitlines())
        self.assertEqual(snapshot(self.repo), before)  # .gitignore, exclude and pipeline.json untouched

    def test_check_prepared_repo_ok(self):
        write(self.repo, "pipeline.json", '{"worktrees": true, "gates": [{"name": "u", "cmd": "echo hi"}]}')
        self.run_main()
        rc, text = self.run_check()
        self.assertEqual(rc, 0)
        self.assertEqual(text, "ok\n")

    def test_check_reports_worktrees_problem_and_exits_1(self):
        write(self.repo, "pipeline.json", '{"max_tasks": 3}')
        self.run_main()  # prepared, so only the worktrees problem is left
        rc, text = self.run_check()
        self.assertEqual(rc, 1)
        self.assertIn("report: pipeline.json: no `worktrees`", text)
        self.assertNotIn("missing: ", text)

    def test_check_with_dry_run_or_add_worktrees_is_argparse_error(self):
        for extra in (["--dry-run"], ["--add-worktrees"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                prepare_repo.main(["--dir", self.repo, "--check", *extra])
            self.assertEqual(cm.exception.code, 2, extra)

    def test_existing_docs_section_and_tracked_claude_untouched(self):
        os.makedirs(os.path.join(self.repo, "docs"))
        write(self.repo, "CLAUDE.md", "# x\n\n## Docs\nsee elsewhere\n")
        key = os.path.join(self.repo, "CLAUDE.md")
        before = snapshot(self.repo)[key]
        self.run_main()
        self.assertEqual(snapshot(self.repo)[key], before)
        self.assertNotIn("CLAUDE.md", lines(self.repo))
        write(self.repo, "CLAUDE.md", "# tracked\n")
        git("-C", self.repo, "add", "-f", "CLAUDE.md")
        self.run_main()
        with open(os.path.join(self.repo, "CLAUDE.md")) as fh:
            self.assertEqual(fh.read(), "# tracked\n")

    def test_worktrees_reported_then_added_without_touching_values(self):
        write(self.repo, "pipeline.json", '{\n  "max_tasks": 3\n}\n')
        self.assertIn("report: pipeline.json: no `worktrees`", self.run_main())
        self.run_main("--add-worktrees")
        with open(os.path.join(self.repo, "pipeline.json")) as fh:
            text = fh.read()
        self.assertEqual(json.loads(text), {"worktrees": True, "max_tasks": 3})
        self.assertIn('"max_tasks": 3\n}', text)
        self.assertNotIn("no `worktrees`", self.run_main("--add-worktrees"))

    def test_worktrees_existing_false_kept_and_empty_object(self):
        write(self.repo, "pipeline.json", '{"worktrees": false}')
        self.run_main("--add-worktrees")
        with open(os.path.join(self.repo, "pipeline.json")) as fh:
            self.assertEqual(fh.read(), '{"worktrees": false}')
        write(self.repo, "pipeline.json", "{}")
        self.run_main("--add-worktrees")
        with open(os.path.join(self.repo, "pipeline.json")) as fh:
            self.assertEqual(json.loads(fh.read()), {"worktrees": True})

    def test_malformed_audit_lines_reported_never_rewritten(self):
        block = "# t\n```audit-tools\n# c\nruff | . | ruff check .\nok | . | a | p\n```\n"
        write(self.repo, "AUDIT.md", block)
        text = self.run_main()
        self.assertIn("AUDIT.md:4: audit-tools line has 3 fields", text)
        self.assertNotIn("AUDIT.md:5", text)
        with open(os.path.join(self.repo, "AUDIT.md")) as fh:
            self.assertEqual(fh.read(), block)

    def test_no_audit_block_nothing_invented(self):
        write(self.repo, "AUDIT.md", "# only text\n")
        text = self.run_main()
        self.assertNotIn("audit-tools", text)
        with open(os.path.join(self.repo, "AUDIT.md")) as fh:
            self.assertEqual(fh.read(), "# only text\n")

    def test_toolchain_missing_tool_and_builtin_skipped(self):
        write(
            self.repo, "pipeline.json", json.dumps({"gates": [{"name": "t", "cmd": "cd sub && FOO=1 no-such-tool-xyz --x"}, {"name": "u", "cmd": "echo hi"}]})
        )
        text = self.run_main()
        self.assertIn("report: gate `t`: `no-such-tool-xyz` is not on PATH", text)
        self.assertNotIn("`cd`", text)
        self.assertNotIn("gate `u`", text)

    def test_toolchain_pytest_not_importable(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "fakepy")
            write(d, "fakepy", "#!/bin/sh\nexit 1\n")
            os.chmod(fake, 0o755)
            write(self.repo, "pipeline.json", json.dumps({"gates": [{"name": "t", "cmd": f"{fake} -m pytest"}]}))
            self.assertIn("cannot import `pytest`", self.run_main())

    def report_of(self, cfg):
        write(self.repo, "pipeline.json", json.dumps(cfg))
        clear_cache()
        return prepare_repo.report(self.repo)

    def test_report_no_gates(self):
        text = "\n".join(self.report_of({"worktrees": True}))
        self.assertIn("pipeline.json: no `gates` list", text)
        self.assertIn("(or it is empty)", "\n".join(self.report_of({"worktrees": True, "gates": []})))

    def test_report_gates_present_silent(self):
        text = "\n".join(self.report_of({"worktrees": True, "gates": [{"name": "u", "cmd": "echo hi"}]}))
        self.assertNotIn("no `gates` list", text)

    def test_report_no_pipeline_json_silent(self):
        clear_cache()
        self.assertNotIn("no `gates` list", "\n".join(prepare_repo.report(self.repo)))

    def test_report_docs_link_tool_missing(self):
        cfg = {"gates": [{"name": "u", "cmd": "echo hi"}], "docs_links_cmd": "no-such-links-tool-xyz --check"}
        text = "\n".join(self.report_of(cfg))
        self.assertIn("`no-such-links-tool-xyz`, which is not on PATH and not a repo file", text)
        self.assertIn("agent-pipeline/tools/docs_links.py", text)

    def test_report_docs_link_tool_present_as_repo_file_silent(self):
        write(self.repo, "linkcheck", "#!/bin/sh\n")
        cfg = {"gates": [{"name": "u", "cmd": "echo hi"}], "docs_links_cmd": "linkcheck --check"}
        self.assertNotIn("docs_links_cmd", "\n".join(self.report_of(cfg)))

    def test_crlf_files_keep_their_line_ending(self):
        with open(os.path.join(self.repo, ".gitignore"), "wb") as fh:
            fh.write(b"build/\r\n")
        with open(os.path.join(self.repo, "pipeline.json"), "wb") as fh:
            fh.write(b'{\r\n  "a": 1\r\n}\r\n')
        write(self.repo, "pyproject.toml", "")
        self.run_main("--add-worktrees")
        for name in (".gitignore", "pipeline.json"):
            with open(os.path.join(self.repo, name), "rb") as fh:
                data = fh.read()
            self.assertNotIn(b"\n", data.replace(b"\r\n", b""), name)  # no bare LF
        self.assertEqual(json.load(open(os.path.join(self.repo, "pipeline.json")))["worktrees"], True)

    def test_an_existing_claude_md_is_never_edited_only_reported(self):
        os.makedirs(os.path.join(self.repo, "docs"))
        write(self.repo, "CLAUDE.md", "# my notes\n")
        text = self.run_main()
        self.assertEqual(open(os.path.join(self.repo, "CLAUDE.md")).read(), "# my notes\n")
        self.assertNotIn("CLAUDE.md", "\n".join(lines(self.repo)))
        self.assertIn("report: CLAUDE.md: no `## Docs` section", text)

    def test_ignore_lines_match_by_directory_negations_win_and_tracked_dirs_stay(self):
        write(self.repo, "package.json", "{}")
        write(self.repo, ".gitignore", "/node_modules\n!dist/\n")
        self.run_main()
        self.assertEqual(ignore_lines(self.repo).count("node_modules/"), 0)
        self.assertNotIn("dist/", ignore_lines(self.repo))
        os.makedirs(os.path.join(self.repo, "target"))
        write(self.repo, "Cargo.toml", "")
        write(self.repo, "target/keep.txt", "x")
        git("-C", self.repo, "add", "-f", "target/keep.txt")
        self.run_main()
        self.assertNotIn("target/", ignore_lines(self.repo))  # the repo tracks it

    def test_toolchain_words_skip_keywords_variables_and_subshell_parens(self):
        from pipeline.prepare_checks import _first_words

        cases: tuple[tuple[str, list[str]], ...] = (
            ("(cd a && make)", ["make"]),
            ("for i in a; do foo; done", ["foo"]),
            ("! grep x f", ["grep"]),
            ('bash -c "a && b"', ["bash"]),
            ('cd "a b" && nosuchtool', ["nosuchtool"]),  # quotes no longer hide later commands
            ('VAR="x" ; python3 -m pytest', ["python3"]),  # a lone `;` is not a program
            ("pytest; ruff 'a;b'", ["pytest", "ruff"]),
            ("while read l; do :; done < f", []),  # a redirect is not a program
            ("x 2>&1 | y", ["x", "y"]),
            ("pytest a#b && ruff", ["pytest", "ruff"]),  # `#` inside a word is not a comment
            ("2>&1 pytest", ["pytest"]),
            ("FOO=1 2>/dev/null pytest", ["pytest"]),
            ("ruff check ${SRC}", ["ruff"]),  # `${VAR}` is a word, not a group cut
            ("pytest -n ${JOBS:-4} tests", ["pytest"]),
            ("ruff check ${A:-(x)}", ["ruff"]),  # a parenthesis inside `${...}` is not a group cut
            ("find . -name x -exec rm {} +", ["find"]),  # `{}` inside a word is not a cut
            ("{ ruff check; }", ["ruff"]),  # a brace group word is not a program
            ("python3 -I - <<'EOF'\nimport os\nEOF", ["python3"]),  # a heredoc body is dropped first
        )
        for cmd, want in cases:
            self.assertEqual([w for w, _ in _first_words(cmd)], want, cmd)

    def test_a_tracked_claude_md_deleted_from_the_tree_is_not_recreated(self):
        os.makedirs(os.path.join(self.repo, "docs"))
        write(self.repo, "CLAUDE.md", "# notes\n")
        git("-C", self.repo, "add", "CLAUDE.md")
        os.remove(os.path.join(self.repo, "CLAUDE.md"))
        self.run_main()
        self.assertFalse(os.path.exists(os.path.join(self.repo, "CLAUDE.md")))

    def test_an_anchored_negation_stops_the_ignore_line(self):
        write(self.repo, "Cargo.toml", "")
        write(self.repo, ".gitignore", "!/target/\n")
        self.run_main()
        self.assertNotIn("target/", ignore_lines(self.repo))

    def test_the_probe_sees_pythonpath_like_the_gate_does(self):
        with tempfile.TemporaryDirectory() as libs:
            write(libs, "zzmod.py", "")
            from pipeline import prepare_checks

            with mock.patch.dict(os.environ, {"PYTHONPATH": libs}):
                self.assertTrue(prepare_checks._probe(sys.executable, "zzmod"))
            self.assertFalse(prepare_checks._probe(sys.executable, "zzmod"))

    def test_the_import_probe_does_not_run_project_code(self):
        marker = os.path.join(self.repo, "ran.txt")
        write(self.repo, "pytest.py", f"open({marker!r}, 'w').write('x')\n")
        write(self.repo, "pipeline.json", json.dumps({"gates": [{"name": "t", "cmd": f"{sys.executable} -m pytest"}]}))
        old = os.getcwd()
        os.chdir(self.repo)
        try:
            self.run_main()
        finally:
            os.chdir(old)
        self.assertFalse(os.path.exists(marker))

    def claude(self):
        with open(os.path.join(self.repo, "CLAUDE.md")) as fh:
            return fh.read()

    def test_languages_write_no_claude_md_section(self):
        write(self.repo, "Cargo.toml", "")
        write(self.repo, "package.json", "{}")
        self.run_main()
        self.assertFalse(os.path.exists(os.path.join(self.repo, "CLAUDE.md")))
        self.assertNotIn("CLAUDE.md", lines(self.repo))

    def test_existing_claude_md_left_byte_equal_with_languages(self):
        write(self.repo, "Cargo.toml", "")
        write(self.repo, "CLAUDE.md", "# mine\n")
        out = self.run_main()
        self.assertEqual(self.claude(), "# mine\n")
        self.assertNotIn("Guidelines", out)

    def test_dry_run_with_languages_writes_nothing(self):
        write(self.repo, "Cargo.toml", "")
        before = snapshot(self.repo)
        out = self.run_main("--dry-run")
        self.assertNotIn("Guidelines", out)
        self.assertEqual(snapshot(self.repo), before)

    def test_docs_section_only_in_new_file(self):
        os.makedirs(os.path.join(self.repo, "docs"))
        write(self.repo, "pyproject.toml", "")
        self.run_main()
        text = self.claude()
        self.assertIn("## Docs", text)
        self.assertNotIn("## Guidelines", text)
        self.assertEqual(lines(self.repo).count("CLAUDE.md"), 1)

    def test_conventions_section_in_new_claude_md(self):
        os.makedirs(os.path.join(self.repo, "docs"))
        self.run_main()
        text = self.claude()
        self.assertIn("## Conventions", text)
        self.assertLess(text.index("## Docs"), text.index("## Conventions"))  # written after the Docs section
        self.assertIn("`docs/modules/`", text)
        self.assertEqual(self.run_main().splitlines()[0], "already prepared")  # second run: nothing left to add

    def test_report_missing_conventions(self):
        os.makedirs(os.path.join(self.repo, "docs"))
        write(self.repo, "CLAUDE.md", "# x\n\n## Docs\nsee docs/\n")
        before = self.claude()
        out = self.run_main()
        self.assertIn("report: CLAUDE.md: no `## Conventions` section", out)
        self.assertEqual(self.claude(), before)  # the owner's file is never edited

    def test_no_conventions_report_without_docs_folder(self):
        write(self.repo, "CLAUDE.md", "# x\n")
        self.assertNotIn("## Conventions", self.run_main())


DEV_SH_FMT = 'case "$1" in\n  fmt)   run ruff format "${@:2}" ;;\n  check) run true ;;\nesac\n'
DEV_SH_NO_FMT = 'case "$1" in\n  check) run true ;;\nesac\n'
FMT_KEY = "dev_format_cmd"
DEV_SH_FMT_CMD = "cs-qrun -- scripts/dev.sh fmt"
RUFF_FMT_CMD = "cs-qrun -- .venv/bin/ruff format"


class DevFormatCmdTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.repo = os.path.join(t.name, "r")
        os.makedirs(self.repo)
        git("init", "-q", self.repo)
        clear_cache()
        self.addCleanup(clear_cache)

    def write_dev_sh(self, text):
        os.makedirs(os.path.join(self.repo, "scripts"), exist_ok=True)
        write(self.repo, os.path.join("scripts", "dev.sh"), text)

    def write_ruff(self):
        os.makedirs(os.path.join(self.repo, ".venv", "bin"), exist_ok=True)
        write(self.repo, os.path.join(".venv", "bin", "ruff"), "")

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            prepare_repo.main(["--dir", self.repo, *args])
        clear_cache()
        return out.getvalue()

    def settings(self):
        with open(os.path.join(self.repo, "pipeline.json")) as fh:
            return json.load(fh)

    def test_dev_sh_fmt_case_sets_qrun_format_cmd(self):
        self.write_dev_sh(DEV_SH_FMT)
        self.run_main()
        self.assertEqual(self.settings(), {FMT_KEY: DEV_SH_FMT_CMD})

    def test_venv_ruff_sets_qrun_ruff_format_cmd(self):
        self.write_ruff()
        self.run_main()
        self.assertEqual(self.settings(), {FMT_KEY: RUFF_FMT_CMD})

    def test_dev_sh_fmt_case_wins_over_venv_ruff(self):
        self.write_dev_sh(DEV_SH_FMT)
        self.write_ruff()
        self.run_main()
        self.assertEqual(self.settings(), {FMT_KEY: DEV_SH_FMT_CMD})

    def test_no_known_formatter_writes_no_key(self):
        self.write_dev_sh(DEV_SH_NO_FMT)
        self.run_main()
        self.assertFalse(os.path.exists(os.path.join(self.repo, "pipeline.json")))

    def test_other_keys_kept_when_key_is_added(self):
        write(self.repo, "pipeline.json", '{\n  "max_tasks": 3,\n  "gates": []\n}\n')
        self.write_ruff()
        self.run_main()
        self.assertEqual(self.settings(), {"max_tasks": 3, "gates": [], FMT_KEY: RUFF_FMT_CMD})

    def test_crlf_pipeline_json_keeps_crlf_endings(self):
        with open(os.path.join(self.repo, "pipeline.json"), "wb") as fh:
            fh.write(b'{\r\n  "max_tasks": 3\r\n}\r\n')
        self.write_ruff()
        self.run_main()
        with open(os.path.join(self.repo, "pipeline.json"), "rb") as fh:
            data = fh.read()
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))  # no bare LF
        self.assertEqual(self.settings(), {"max_tasks": 3, FMT_KEY: RUFF_FMT_CMD})

    def test_existing_value_never_replaced(self):
        write(self.repo, "pipeline.json", json.dumps({FMT_KEY: "make fmt"}))
        self.write_dev_sh(DEV_SH_FMT)
        self.write_ruff()
        self.run_main()
        self.assertEqual(self.settings(), {FMT_KEY: "make fmt"})

    def test_explicit_null_value_never_replaced(self):
        write(self.repo, "pipeline.json", json.dumps({FMT_KEY: None}))
        self.write_ruff()
        self.run_main()
        self.assertEqual(self.settings(), {FMT_KEY: None})

    def test_second_run_changes_nothing(self):
        self.write_ruff()
        self.run_main()
        before = snapshot(self.repo)
        self.assertIn("already prepared", self.run_main())
        self.assertEqual(snapshot(self.repo), before)

    def test_dry_run_writes_nothing(self):
        self.write_dev_sh(DEV_SH_FMT)
        before = snapshot(self.repo)
        text = self.run_main("--dry-run")
        self.assertIn(f'pipeline.json: "{FMT_KEY}": "{DEV_SH_FMT_CMD}"', text)
        self.assertEqual(snapshot(self.repo), before)

    def test_unparsable_pipeline_json_never_rewritten(self):
        self.write_ruff()
        write(self.repo, "pipeline.json", "{ not json")
        with self.assertRaises(ConfigError):  # the project settings reader names the bad file; nothing is rewritten
            prepare_repo.prepare(self.repo)
        with open(os.path.join(self.repo, "pipeline.json")) as fh:
            self.assertEqual(fh.read(), "{ not json")

    def test_dev_brief_names_the_written_format_cmd(self):
        self.write_dev_sh(DEV_SH_FMT)
        self.run_main()
        note = briefs_notes.dev_format_note(types.SimpleNamespace(dir=self.repo))
        self.assertIn(f"`{DEV_SH_FMT_CMD}`", note)


class WrapperTest(unittest.TestCase):
    """cs-prepare-repo as it is started by hand: the generated bin wrapper, from another folder."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.repo = t.name
        git("init", "-q", self.repo)

    def check(self, config):
        with open(os.path.join(self.repo, "pipeline.json"), "w") as fh:
            json.dump(config, fh)
        wrapper = os.path.join(str(pipeline_src()), "bin", "cs-prepare-repo")
        return subprocess.run([wrapper, "--check", "--dir", self.repo], cwd="/", capture_output=True, text=True, check=False)

    def test_check_runs_from_the_wrapper(self):
        res = self.check({})
        self.assertEqual((res.returncode, res.stderr), (1, ""))
        self.assertIn("missing: ", res.stdout)

    def test_check_reports_ci_drift_before_any_planning(self):
        flows = os.path.join(self.repo, ".github", "workflows")
        os.makedirs(flows)
        with open(os.path.join(flows, "ci.yml"), "w") as fh:
            fh.write("jobs:\n  t:\n    steps:\n      - run: make lint\n      - run: make test\n")
        gates = {"gates": [{"name": "test", "cmd": "make test"}]}
        drift = [ln for ln in self.check(gates).stdout.splitlines() if "ci-drift" in ln]
        self.assertEqual(len(drift), 1)
        self.assertIn("CI runs `make lint`", drift[0])
        self.assertNotIn("ci-drift", self.check({**gates, "ci_drift_ignore": ["make lint"]}).stdout)
        self.assertNotIn("ci-drift", self.check({"gates": []}).stdout)  # the missing gate list has its own line


if __name__ == "__main__":
    unittest.main()
