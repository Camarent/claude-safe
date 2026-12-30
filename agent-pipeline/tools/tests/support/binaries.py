"""requires_binary(name): skip decorator for tests that run a real binary. The skip reason names the binary, so a skipped test says what is missing
(`needs the gitleaks binary on PATH`) instead of passing unnoticed. CI installs the binaries its tests need (.github/workflows/ci.yml).

install_fake(bin_dir, name, source): writes a stand-in for a binary a test cannot rely on (rsync, jq) as an executable script.
FAKE_RSYNC and FAKE_JQ implement only the options and filters the install script uses; any other filter exits 3 instead of guessing."""

import importlib.util
import shutil
import sys
import unittest
from pathlib import Path


def requires_binary(name: str):
    """Skip the decorated test unless `name` is on PATH; the skip reason names the binary."""
    return unittest.skipUnless(shutil.which(name), f"needs the {name} binary on PATH (install it, or run where CI installs it)")


def requires_module(name: str):
    """Skip the decorated test unless this interpreter can run `python -m NAME`, the way the tools start it; a binary NAME on PATH proves nothing here."""
    return unittest.skipUnless(importlib.util.find_spec(name), f"needs `python -m {name}` in this interpreter (install it, or run where CI installs it)")


def install_fake(bin_dir: Path, name: str, source: str) -> Path:
    """Write `source` as the executable `name` in bin_dir; it runs under this interpreter in isolated mode (-I)."""
    path = bin_dir / name
    path.write_text(f"#!{sys.executable} -I\n{source}", encoding="utf-8")
    path.chmod(0o755)
    return path


# rsync -a [--exclude=P] [-n] [-i] [-c] SRC DST: copies the files of SRC into DST/<basename of SRC>. A dry run (-n -i) prints
# `>f+++++++++ PATH` for a new file and `>f.st...... PATH` for a differing one (PATH relative to DST). Files are always compared by bytes.
FAKE_RSYNC = """import fnmatch
import shutil
import sys
from pathlib import Path

flags, excludes, pos = set(), [], []
for arg in sys.argv[1:]:
    if arg.startswith("--exclude="):
        excludes.append(arg[len("--exclude="):])
    elif arg.startswith("-") and len(arg) > 1:
        flags.update(arg[1:])
    else:
        pos.append(arg)
src, dst = Path(pos[-2]), Path(pos[-1])
if not src.is_dir():
    print(f"rsync: change_dir {src} failed", file=sys.stderr)
    sys.exit(23)
for path in sorted(src.rglob("*")):
    rel = path.relative_to(src)
    if not path.is_file() or any(fnmatch.fnmatch(part, pat) for part in rel.parts for pat in excludes):
        continue
    out = Path(src.name) / rel
    target = dst / out
    if target.exists() and target.read_bytes() == path.read_bytes():
        continue
    if "n" in flags:
        if "i" in flags:
            kind = ">f.st......" if target.exists() else ">f+++++++++"
            print(f"{kind} {out.as_posix()}")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
"""

# jq for the three filters of the install script: `-e .hooks` (exit 1 when the value is null or false), the `(.. | strings)` gsub
# that points cs-*-guard hooks at ~/.claude/bin, and `-s .[0] * .[1]` (deep merge, the right side wins for scalars).
FAKE_JQ = """import json
import re
import sys

args = sys.argv[1:]
flt = next(a for a in args if not a.startswith("-"))
files = [a for a in args if not a.startswith("-")][1:]
docs = []
for name in files:
    with open(name, encoding="utf-8") as fh:
        docs.append(json.load(fh))
GUARD = re.compile(r"(?<![/])(?P<n>cs-[a-z]+-guard)")


def rewrite(value):
    if isinstance(value, str):
        return GUARD.sub(lambda m: "$HOME/.claude/bin/" + m.group("n"), value)
    if isinstance(value, list):
        return [rewrite(v) for v in value]
    if isinstance(value, dict):
        return {k: rewrite(v) for k, v in value.items()}
    return value


def merge(left, right):
    if isinstance(left, dict) and isinstance(right, dict):
        out = dict(left)
        for k, v in right.items():
            out[k] = merge(left[k], v) if k in left else v
        return out
    return right


if flt == ".hooks":
    value = docs[0].get("hooks") if isinstance(docs[0], dict) else None
    print(json.dumps(value))
    sys.exit(0 if value not in (None, False) else 1)
if flt.startswith("(.. | strings)"):
    result = rewrite(docs[0])
elif flt == ".[0] * .[1]":
    result = merge(docs[0], docs[1])
else:
    print(f"jq fake: unsupported filter {flt}", file=sys.stderr)
    sys.exit(3)
print(json.dumps(result, indent=2))
"""
