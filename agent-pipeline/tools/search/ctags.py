"""Symbols by name: the one call of universal-ctags (symbols of a list of files) and the lookup in the symbols the search index holds."""

import json
import os
import subprocess
import tempfile
from collections.abc import Iterator

from pipeline.configuration import ENV_SCRATCH_DIR


def _temp_dir() -> str | None:
    """The session's scratch folder when one is set and exists, else None (the system default)."""
    d = os.environ.get(ENV_SCRATCH_DIR, "")
    return d if os.path.isdir(d) else None


def tags(files, cwd, languages=None) -> Iterator[dict]:
    """One record per symbol of FILES (absolute paths). Raises OSError when ctags is not installed.

    ctags cannot stream: it always collects its output in a file, by default a named one in /tmp that stays behind when ctags is killed. Here it
    writes to a file without a name, so the system frees the space as soon as the processes end, however they end."""
    with tempfile.TemporaryFile(dir=_temp_dir()) as out:
        only = [f"--languages={languages}"] if languages else []
        subprocess.run(
            ["ctags", "--sort=no", "--output-format=json", "--fields=+nKS", *only, "-f", f"/dev/fd/{out.fileno()}", "-L", "-"],
            input="\n".join(files),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            cwd=cwd,
            check=False,
            pass_fds=[out.fileno()],
        )
        out.seek(0)
        for line in out:
            try:
                record = json.loads(line)
            except ValueError:  # one malformed ctags line: skip that symbol only
                continue
            if record.get("_type") == "tag":  # a tags file also opens with records about ctags itself
                yield record


def name_rank(name, text) -> int | None:
    """How well symbol NAME matches TEXT: 0 the same, 1 starts with it, 2 contains it (1 and 2 ignore case), None not at all."""
    low = name.lower()
    return 0 if name == text else 1 if low.startswith(text.lower()) else 2 if text.lower() in low else None


def indexed(con, text, exts) -> list[tuple[int, str, int, str, str]]:
    """[(name_rank, path, line, kind, qualified name)] of the symbols in the index CON whose name matches TEXT, in files that end in one of EXTS."""
    out = []
    for path, line, kind, name, scope in con.execute("select path, line, kind, name, scope from symbols where instr(lower(name), ?)", (text.lower(),)):
        rank = name_rank(name, text)
        if rank is not None and path.endswith(exts):
            out.append((rank, path, line, kind, f"{scope}::{name}" if scope else name))
    return out
