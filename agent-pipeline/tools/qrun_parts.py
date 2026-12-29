"""qrun parts: the summary and excerpt parsers of a finished command's output (pytest, unittest, node, cargo, ruff, and the generic fallback).

qrun imports and re-exports these names, so every qrun name keeps working for its callers and tests.
"""

import os
import re

from pipeline.configuration import QRUN_TAP_EXCERPT_LINES

NODE_KEY = re.compile(r"^(?:ℹ|#)\s+(tests|suites|pass|fail|cancelled|skipped|todo)\s+(\d+)\s*$")
CARGO_RES = re.compile(r"^test result: (\w+)\. (\d+) passed; (\d+) failed; (\d+) ignored")
PYTEST = re.compile(r"^(?:=+ )?(\d+ (?:passed|failed|skipped|errors?)\b.*) in [\d.]+s")  # `=== ... ===` (default) or bare `-q` line
UNITTEST_RAN = re.compile(r"^Ran (\d+) tests? in [\d.]+s")
UNITTEST_END = re.compile(r"^(?:OK|FAILED)\b")
UNITTEST_SKIP = re.compile(r"\bskipped=(\d+)")
ENV_FAIL_ON_SKIP = "CI"  # set to 1: skipped unittest tests make a green run exit 3 (as ptest.py)
FAILWORD = re.compile(r"FAIL|ERROR|not ok|Error:")
RUFF_FOUND = re.compile(r"^Found (\d+) errors?\b")  # ruff's closing count line
RUFF_KEEP = re.compile(r"^(?:\S.*:\d+:\d+: [A-Z]{1,4}\d{3,4} |[A-Z]{1,4}\d{3,4} (?:\[\*\] )?|\s*--> \S+:\d+:\d+|\s*help: )")  # concise or full format


def _node_summary(lines):
    node = {}
    for line in lines:
        m = NODE_KEY.match(line.strip())
        if m:
            node[m.group(1)] = int(m.group(2))
    if "tests" in node and "pass" in node:
        t = node["tests"]
        sk = node.get("skipped", 0)
        txt = f"node: {node['pass']} pass, {node.get('fail', 0)} fail, {node.get('todo', 0)} todo, {sk} skipped"
        return txt, t, sk
    return None


def _cargo_summary(lines):
    res = [CARGO_RES.match(line) for line in lines]
    hits = [m for m in res if m]
    if not hits:
        return None
    p = sum(int(m.group(2)) for m in hits)
    f = sum(int(m.group(3)) for m in hits)
    i = sum(int(m.group(4)) for m in hits)
    return f"cargo: {p} passed, {f} failed, {i} ignored", p + f + i, i


def _pytest_summary(lines):
    for line in reversed(lines):
        m = PYTEST.search(line)
        if m:
            s = m.group(1)
            n = sum(int(x) for x in re.findall(r"(\d+) (?:passed|failed|error)", s))
            sk = sum(int(x) for x in re.findall(r"(\d+) skipped", s))
            return "pytest: " + s, n + sk, sk
    return None


def _ruff_summary(lines):
    found = [int(m.group(1)) for m in (RUFF_FOUND.match(line) for line in lines) if m]
    if not found:
        return None
    return f"ruff: {found[-1]} findings", found[-1], 0


def _unittest_summary(lines):
    ran = [int(m.group(1)) for m in (UNITTEST_RAN.match(line) for line in lines) if m]
    ends = [line for line in lines if UNITTEST_END.match(line)]
    if not ran or not ends:
        return None
    m = UNITTEST_SKIP.search(ends[-1])
    sk = int(m.group(1)) if m else 0
    strict = os.environ.get(ENV_FAIL_ON_SKIP) == "1"  # `skipUnless(tool installed)` is normal outside CI
    return f"unittest: {ran[-1]} run, {sk} skipped", ran[-1], sk if strict else 0


def summary(lines):
    """Return (text, total, skipped) or None."""
    return _node_summary(lines) or _cargo_summary(lines) or _pytest_summary(lines) or _ruff_summary(lines) or _unittest_summary(lines)


def _node_failing_blocks(lines, start):
    """Split the 'failing tests:' section after line START into one block of lines per failed test."""
    blocks, cur = [], None
    for line in lines[start + 1 :]:
        if re.match(r"^(?:ℹ|#)\s", line):
            break
        if line.startswith("test at ") or (cur is None and line.strip()):
            cur = [line.rstrip()]
            blocks.append(cur)
        elif cur is not None and line.strip():
            cur.append(line.rstrip())
    return blocks


def _node_block_keep(block):
    """Keep a failure block's text and its first user stack frame (no node: internals); at most 8 lines."""
    keep, frame = [], False
    for line in block:
        s = line.strip()
        if s.startswith("at "):
            if not frame and "node:" not in s:
                keep.append(line)
                frame = True
            continue
        keep.append(line)
    return keep[:8]


def _node_tap_excerpts(lines):
    """TAP output (no 'failing tests:' section): each 'not ok' line plus its indented detail."""
    out = []
    i = 0
    while i < len(lines):
        if re.match(r"^\s*not ok\b", lines[i]):
            blk = [lines[i].rstrip()]
            j = i + 1
            while (
                j < len(lines)
                and (lines[j].startswith(" ") or lines[j].startswith("#"))
                and not re.match(r"^\s*(not )?ok\b", lines[j])
                and len(blk) < QRUN_TAP_EXCERPT_LINES
            ):
                if lines[j].strip() and "node:" not in lines[j]:
                    blk.append(lines[j].rstrip())
                j += 1
            out.extend(blk[:QRUN_TAP_EXCERPT_LINES])
            i = j
        else:
            i += 1
    return out


def node_excerpts(lines):
    start = next((i for i, line in enumerate(lines) if line.strip().endswith("failing tests:")), None)
    if start is None:
        return _node_tap_excerpts(lines)
    out = []
    for b in _node_failing_blocks(lines, start):
        out.extend(_node_block_keep(b))
    return out


def _cargo_stdout_blocks(lines):
    """The '---- name stdout ----' panic sections, 8 lines each at most."""
    out, i = [], 0
    while i < len(lines):
        if re.match(r"^---- .* stdout ----$", lines[i]):
            blk = [lines[i]]
            i += 1
            while i < len(lines) and lines[i].strip() != "failures:" and not lines[i].startswith("----"):
                if lines[i].strip():
                    blk.append(lines[i].rstrip())
                i += 1
            out.extend(blk[:8])
        else:
            i += 1
    return out


def _cargo_failure_names(lines):
    """The indented test names listed under a 'failures:' heading."""
    out = []
    for k, line in enumerate(lines):
        if line.strip() == "failures:" and k + 1 < len(lines) and lines[k + 1].startswith("    "):
            j = k
            while j + 1 < len(lines) and (lines[j + 1].startswith("    ") or j == k):
                j += 1
                if lines[j].strip():
                    out.append(lines[j].rstrip())
    return out


def cargo_excerpts(lines):
    out = _cargo_stdout_blocks(lines) + _cargo_failure_names(lines)
    out.extend(line for line in lines if line.startswith("test result: FAILED"))
    return out


def generic_excerpts(lines: list[str]) -> list[str]:
    out: list[str] = []
    for i, line in enumerate(lines):
        if FAILWORD.search(line):
            if i > 0 and lines[i - 1].rstrip() and lines[i - 1] not in out[-1:]:
                out.append(lines[i - 1].rstrip())
            out.append(line.rstrip())
    return out
