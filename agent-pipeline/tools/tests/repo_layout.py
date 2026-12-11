"""Test helper: find the repo root, and the pipeline source dir under it, from any path inside the repo.

The root is the first ancestor that holds every marker file. The walk never counts levels, so a test file keeps working when it moves."""

import sys
from pathlib import Path

# A test file run alone through ptest has no tools dir on sys.path: put it there before importing pipeline.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.configuration.pipeline_src import pipeline_src_dir

REPO_MARKER_FILES = ("pipeline.json", "scripts/dev.sh")


def repo_root(start) -> Path:
    """Return the first ancestor of start (start itself when it is a dir) that holds every REPO_MARKER_FILES entry.

    Raises RuntimeError when no ancestor holds them: the path is outside the repo."""
    here = Path(start).resolve()
    if not here.is_dir():
        here = here.parent
    for candidate in (here, *here.parents):
        if all((candidate / marker).is_file() for marker in REPO_MARKER_FILES):
            return candidate
    raise RuntimeError(f"no repo root above {start}: no ancestor holds {' and '.join(REPO_MARKER_FILES)}; run the test from inside the repo")


def pipeline_src(start=__file__) -> Path:
    """Return the pipeline source dir of the repo that holds start."""
    return pipeline_src_dir(repo_root(start))
