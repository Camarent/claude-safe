"""The synthetic shop project of tests/fixtures/find_eval.json (Python, TypeScript, Go, Rust, docs, records of earlier tasks) as a search test sees it:
written to a temp dir, with definitions found by a regular expression (no ctags) and no embedder."""

import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from search import ask_index
from tests.support.tmpdirs import tracked_mkdtemp

FIXTURE = Path(__file__).parent.parent / "fixtures" / "find_eval.json"
DEFINITION_RE = re.compile(r"^(?:export |pub )?(def|class|function|func|fn|interface) (\w+)")
RECORDS_AT = 1000.0  # when the tasks of the records were done
KINDS = {"class": "class", "interface": "interface"}


def _tags(files, _cwd):
    for path in files:
        for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
            if found := DEFINITION_RE.match(line):
                yield {"name": found[2], "path": path, "line": n, "kind": KINDS.get(found[1], "function")}


def write_records(root, records) -> None:
    """The stage folders of RECORDS under ROOT/.work, as the driver leaves them: a task list and the events; only the first one has a time."""
    for stage in records:
        folder = Path(root, ".work", stage["stage"])
        folder.mkdir(parents=True, exist_ok=True)
        folder.joinpath("TASKS.md").write_text("".join(f"- {t['id']} {t['title']} - owner haiku\n" for t in stage["tasks"]), encoding="utf-8")
        events = [{"ev": "start", "ts": stage.get("at", RECORDS_AT)}, *({"ev": "scope", "task": t["id"], "edited": t["edited"]} for t in stage["tasks"])]
        folder.joinpath("metrics.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


class SearchRepoCase(unittest.TestCase):
    """A test with the shop project in self.root; `records` False leaves out the earlier tasks."""

    records = True

    def setUp(self):
        self.shop = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.root = tracked_mkdtemp()
        for path, text in self.shop["files"].items():
            full = Path(self.root, path)
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text(text, encoding="utf-8")
        if self.records:
            write_records(self.root, self.shop["records"])
        ask_index.LAST.clear()
        for p in (
            mock.patch.dict(os.environ, {"CODE_INDEX_CACHE": os.path.join(self.root, "cache", "vectors.db")}),
            mock.patch.dict(ask_index._emb, {"m": None}, clear=True),
            mock.patch.object(ask_index.ctags, "tags", side_effect=_tags),
        ):
            p.start()
            self.addCleanup(p.stop)
