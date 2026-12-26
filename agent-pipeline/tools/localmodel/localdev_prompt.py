"""Local developer prompt side: the policy file, task-header parsing, the command allow-list and the appended system prompt.

Callers import these names from this module; it never imports localdev, so there is no cycle.
"""

import json
import os
import re
import sys
from pathlib import Path

from pipeline.configuration import tool_cmd
from pipeline.plan_files import paths_in

LD_HOME = os.environ.get("LOCALDEV_HOME", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))


TEST_PREFIX_KEYS = {
    "predicted paths": "paths",
    "test (loop)": "test",
    "test": "test",
    "profiles": "profiles",
    "read also": "read_also",
    "run also": "run_also",
}


def load_policy():
    return json.loads(Path(os.path.join(LD_HOME, "policy.json")).read_text(encoding="utf-8"))


def parse_header(text):
    """Settings from the task file's header lines (pipeline task format); backticks around commands are stripped."""
    out: dict = {}
    head = [re.sub(r"^\s*[-*]?\s*", "", line) for line in text.splitlines()[:40]]  # bullets and indent dropped, as the shared reader needs the line start
    for line in head:
        m = re.match(r"([A-Za-z() ]+?)\s*:\s*(.+)$", line)
        if m and m.group(1).strip().lower() in TEST_PREFIX_KEYS:
            k, v = TEST_PREFIX_KEYS[m.group(1).strip().lower()], m.group(2).strip()
            bt = re.search(r"`([^`]+)`", v)
            if k in ("test", "run_also") and bt:
                v = bt.group(1)
            if k != "paths":  # the Predicted paths come from the shared reader below
                out.setdefault(k, v)
        t = re.search(r"(?i)\bturns:\s*(\d+)", line)
        if t:
            out.setdefault("turns", int(t.group(1)))
    paths = paths_in("\n".join(head))
    if paths:
        out["paths"] = ", ".join(paths)
    return out


def command_ok(cmd, policy):
    """A command is allowed when it starts with a ceiling prefix and holds no forbidden word; the part after qrun's `--` is checked too."""
    c = cmd.strip()
    q = f"{tool_cmd('qrun.py')} --"
    inner = c[len(q) :].strip() if c.startswith(q) else c
    if any(w in c for w in policy["forbidden_words"]):
        return False
    return any(inner.startswith(p) for p in policy["bash_prefixes"] if not p.startswith(q))


def _profile_names(kinds, policy, explicit, task_paths):
    """base + the kinds + the explicit profiles (comma list), else those the predicted paths' extensions map to."""
    names = ["base"]
    chosen = [x.strip() for x in (explicit or "").split(",") if x.strip()]
    if not chosen:
        ext = policy["profile_by_extension"]
        chosen = sorted({ext[os.path.splitext(p)[1]] for p in task_paths if os.path.splitext(p)[1] in ext})
    return names + [k for k in kinds if k not in names] + [c for c in chosen if c not in names]


def _architecture_text(root, policy):
    """-> (text, source) of the first architecture file that exists under ROOT, capped in words; ("", "") when none."""
    for src in policy["architecture_sources"]:
        fp = os.path.join(root, src)
        if os.path.isfile(fp):
            with open(fp, encoding="utf-8", errors="replace") as fh:
                words = fh.read().split()
            return "Project architecture (short):\n" + " ".join(words[: policy["architecture_max_words"]]), src
    return "", ""


def system_prompt(root, kinds, policy, explicit=None, task_paths=()):
    """base + profiles + short architecture -> one appended system prompt (capped)."""
    names = _profile_names(kinds, policy, explicit, task_paths)
    parts = []
    for n in names:
        fp = os.path.join(LD_HOME, "profiles", n + ".md")
        if not os.path.isfile(fp):
            sys.exit(f"localdev: unknown profile '{n}' (have: {sorted(f[:-3] for f in os.listdir(os.path.join(LD_HOME, 'profiles')))})")
        parts.append(Path(fp).read_text(encoding="utf-8").strip())
    arch, src = _architecture_text(root, policy)
    if arch:
        parts.append(arch)
        names.append("architecture:" + src)
    return "\n\n".join(parts), names
