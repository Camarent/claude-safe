"""No installed doc and no text of a tool tells a reader to write a name into pipeline.json that the file refuses."""

import ast
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gitx
from pipeline.configuration.defaults import PROJECT_DEFAULTS
from pipeline.configuration.project_file import FILE_KEYS, ROWS
from pipeline.configuration.removed import PLAIN_SETTINGS, REMOVED_SETTINGS, REPLACED_SETTINGS

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
FILE = "pipeline.json"
OTHER_SOURCES = ("pipeline.local.json", "PIPELINE_OVERRIDES")  # these two do take the pipeline's own names
WORDS = {"add_dirs", "allow", "context", "each", "gate", "pr", "repo", "testrun"}  # common words and names of code: a hit only beside the file name
RENAMED = {name for row in ROWS for name in row.sets if "." not in name}
GONE = {*REPLACED_SETTINGS, *REMOVED_SETTINGS}
OWN = {*PROJECT_DEFAULTS, *PLAIN_SETTINGS} - RENAMED  # the pipeline's own settings: real names, but not in this file
HISTORY = ("CHANGELOG.md", "docs/research/", "docs/retro-lessons.md")
INTERNAL = "docs/modules/settings-internal.md"  # the page of the names the code reads
ERROR_LINE = re.compile(rf"^{re.escape(FILE)}: `")  # an example of the error lines
SENTENCE_END = re.compile(r"(?<=[.;]) ")


def _named(text, names) -> set[str]:
    """-> the NAMES that TEXT holds as code: in backticks or quotes, alone, as the head of a value or behind a dot."""
    return {m[1] for m in re.finditer(r"[`\"]([a-z_]+)\b(?![-/(:]|\.py)", text)} & names


def doc_hits(text) -> list[str]:
    """-> the refused names a doc TEXT gives its reader."""
    hits: list[str] = []
    for line in text.splitlines():
        if ERROR_LINE.match(line):
            continue
        if not any(source in line for source in OTHER_SOURCES):
            hits += _named(line, (RENAMED | GONE) - WORDS - set(FILE_KEYS))
        for part in SENTENCE_END.split(line):
            if FILE in part and not any(source in part for source in OTHER_SOURCES):
                hits += _named(part, (RENAMED | GONE | OWN) - set(FILE_KEYS))
    return sorted(set(hits))


def text_hits(source) -> list[str]:
    """-> the refused names that a string of the Python SOURCE, docstrings too, gives beside the name of the file."""
    names = (RENAMED | GONE | OWN) - set(FILE_KEYS)
    hits: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and FILE in node.value:
            for part in SENTENCE_END.split(node.value.replace("\n", " ")):
                if FILE in part and not any(other in part for other in OTHER_SOURCES):
                    hits |= _named(part, names) | {n for n in names if "_" in n and re.search(rf"\b{n}\b", part)}
    return sorted(hits)


def _tracked(pattern) -> list[str]:
    return [f for f in gitx.out(REPO, "ls-files", pattern).split("\n") if f and os.path.isfile(os.path.join(REPO, f))]


def _read(path) -> str:
    with open(os.path.join(REPO, path), encoding="utf-8") as f:
        return f.read()


class NamesInTextsTest(unittest.TestCase):
    def test_no_doc_names_a_refused_key(self):
        docs = [f for f in _tracked("*.md") if not f.startswith(HISTORY) and f != INTERNAL]
        self.assertGreater(len(docs), 50)
        self.assertEqual({f: hits for f in docs if (hits := doc_hits(_read(f)))}, {})

    def test_no_text_of_a_tool_names_a_refused_key(self):
        tools = [f for f in _tracked("agent-pipeline/tools/*.py") if "/tests/" not in f]
        self.assertGreater(len(tools), 100)
        self.assertEqual({f: hits for f in tools if (hits := text_hits(_read(f)))}, {})

    def test_the_rule_finds_each_kind_of_name(self):
        for text, name in (
            ('set `"worktrees": true` in pipeline.json', "worktrees"),
            ("the key `full_test` runs all", "full_test"),
            ("`ci_available` is false where no CI runs", "ci_available"),
            ("pipeline.json `allow` adds commands", "allow"),
        ):
            with self.subTest(name):
                self.assertEqual(doc_hits(text), [name])
        self.assertEqual(text_hits('X = "off: pipeline.json sets no affected_test_cmd"'), ["affected_test_cmd"])

    def test_the_rule_passes_the_file_of_one_pc_and_the_keys_of_the_project(self):
        self.assertEqual(doc_hits("`worktrees` in `pipeline.local.json`; `checks.task` and `env` in pipeline.json"), [])
        self.assertEqual(doc_hits("pipeline.json: `gates` is now `checks.task`"), [])


if __name__ == "__main__":
    unittest.main()
