"""Coverage for ptest: the rc file each test file's run uses, and the combined report over the per-file data.

Each test file writes its own parallel data file into a scratch dir; report_cov drops the files coverage cannot read
(a torn write from a killed process, or an empty file) before it combines the rest, so one bad file cannot cancel the report.
"""

import glob
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

DATA_GLOB = ".coverage.*"  # parallel data file names coverage writes (parallel = True)


def cov_rc(cov_dir, here):
    """Write a coverage rc file measuring the package at HERE with absolute paths; -> its path. Same settings as pyproject.toml."""
    rc = os.path.join(cov_dir, "rc")
    with open(rc, "w") as f:
        f.write(f"[run]\nsource = {here}\nomit = */tests/*\nbranch = True\nparallel = True\npatch = subprocess\ndata_file = {cov_dir}/.coverage\n")
    return rc


def unreadable_data(path):
    """True when coverage cannot read the data file PATH: not a SQLite database, or no coverage_schema table (an empty file)."""
    # as_uri() percent-encodes the path, so a '#' or '?' in a temp dir name is not read as the URI fragment or query
    uri = f"{Path(path).as_uri()}?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as con:
            con.execute("SELECT version FROM coverage_schema").fetchall()
    except sqlite3.Error:
        return True
    return False


def drop_unreadable_data(cov_dir):
    """Remove each parallel data file in COV_DIR that coverage cannot read; -> the names of the removed files, sorted."""
    dropped = []
    for path in sorted(glob.glob(os.path.join(glob.escape(cov_dir), DATA_GLOB))):
        if unreadable_data(path):
            os.remove(path)
            dropped.append(os.path.basename(path))
    return dropped


def report_cov(cov_dir, here, xml_path=None, owns_dir=True):
    """Drop unreadable data, combine the rest, print the report with the pyproject floor and write XML_PATH when given. -> exit code.

    HERE is the package dir the rc file measured; the repo root (pyproject.toml, the report cwd) is its grandparent.
    OWNS_DIR: the run made COV_DIR as a scratch dir, so it is removed at the end. False for a caller's --combine DIR:
    the dir is never removed, and the combined data goes to a scratch dir too, so DIR gains no file. The shards are kept by combine --keep.
    """
    root = os.path.dirname(os.path.dirname(here))
    work = tempfile.mkdtemp(prefix="ptest-cov-combined-")  # the combined .coverage lives here, never in COV_DIR
    try:
        dropped = drop_unreadable_data(cov_dir)
        if dropped:
            print(f"ptest: dropped {len(dropped)} unreadable coverage data file(s): {', '.join(dropped)}")
        base = [sys.executable, "-I", "-m", "coverage"]
        data = f"--data-file={work}/.coverage"
        subprocess.run([*base, "combine", "-q", "--keep", data, cov_dir], cwd=root, check=False)
        # report and xml combine the shards again; --keep-combined leaves them for a --combine DIR
        r = subprocess.run([*base, "report", data, f"--rcfile={root}/pyproject.toml", "--skip-covered", "--keep-combined"], cwd=root, check=False)
        if xml_path:  # before the finally removes WORK (the combined data lives there)
            subprocess.run([*base, "xml", data, f"--rcfile={root}/pyproject.toml", "-o", xml_path, "--keep-combined"], cwd=root, check=False)
        return r.returncode
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if owns_dir:
            shutil.rmtree(cov_dir, ignore_errors=True)
