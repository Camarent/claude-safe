"""find_eval: how well `lp find` names the files a task really edits. Recall@5, recall@10 and MRR over stored cases; no model, no tokens.

  lp eval --cases CASES.json [--repos DIR]

CASES.json is a list of {"q": "the task text", "files": ["a/b.py", ...], "at": 1700000000, "repo": "sub"}.
`repo` is the folder of the case under DIR (default: the folder of
CASES.json; "" is DIR itself). A file the repo does not hold is left out: a task's new files cannot be found. Recall is over all files of all cases;
MRR is the mean of 1/rank of the first right file of a case. Run it before and after a change to the ranking, on cases the change was not
tuned on. The repo of a case is a copy of the code from before its task. `at` (unix seconds) is when the work it belongs to
began: records of tasks done at that time or later would give the answer away and are not used. A case without `at` is ranked without any record."""

import argparse
import contextlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

from search import rank, request
from search.ask_index import connect, refresh

TOPS = (5, 10)


@dataclass(slots=True)
class Score:
    cases: int = 0
    files: int = 0
    first: float = 0.0  # sum of 1/rank of the first right file of each case
    found: tuple[int, ...] = (0,) * len(TOPS)

    def add(self, ranked, right) -> None:
        """One more case: the files as RANKED, and the RIGHT ones."""
        self.cases += 1
        self.files += len(right)
        self.first += next((1 / n for n, path in enumerate(ranked, 1) if path in right), 0.0)
        self.found = tuple(had + len(right.intersection(ranked[:top])) for had, top in zip(self.found, TOPS, strict=True))

    def recall(self, top) -> float:
        return self.found[TOPS.index(top)] / self.files if self.files else 0.0

    def mrr(self) -> float:
        return self.first / self.cases if self.cases else 0.0

    def line(self) -> str:
        return f"cases {self.cases}  files {self.files}  " + "  ".join(f"recall@{t} {self.recall(t):.1%}" for t in TOPS) + f"  MRR {self.mrr():.3f}"


def evaluate(cases, repos) -> Score:
    """The score of the ranking over CASES, whose repos lie under REPOS. Brings each repo's index up to date first."""
    score, ready = Score(), set()
    for case in cases:
        root = os.path.normpath(os.path.join(repos, case.get("repo", "")))
        right = {p for p in case["files"] if os.path.isfile(os.path.join(root, p))}
        if not right:
            continue
        if root not in ready:
            refresh(root)
            ready.add(root)
        with contextlib.closing(connect(root)) as con:
            score.add([h.path for h in rank.rank(con, root, request.questions(root, case["q"]), before=case.get("at", 0))], right)
    return score


def main(argv) -> int:
    ap = argparse.ArgumentParser(prog="lp eval", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", required=True)
    ap.add_argument("--repos")
    a = ap.parse_args(argv)
    score = evaluate(json.loads(Path(a.cases).read_text(encoding="utf-8")), os.path.abspath(a.repos or os.path.dirname(a.cases) or "."))
    print(score.line())
    return 0 if score.cases else 1
