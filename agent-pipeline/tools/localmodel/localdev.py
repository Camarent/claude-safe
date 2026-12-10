#!/usr/bin/env python3
"""Local developer: the Strata model does the token-heavy work, Claude reads a 3-line result.

  python3 -I /root/.claude/tools/localmodel/localdev.py pack --out .work/s/pack-x.md --goal "text or @file" [--max-words 700]
  python3 -I /root/.claude/tools/localmodel/localdev.py bulk --out .work/s/summary.md --instruction "text or @file" IN [IN ...]
  python3 -I /root/.claude/tools/localmodel/localdev.py code --task .work/s/task-1.md [--test "cmd"] [--paths a.py,b/c.py] [--id name] [--profile rust,js]
  python3 -I /root/.claude/tools/localmodel/localdev.py log [--last 10]

A task file can carry its own settings in the pipeline's usual header lines, so the command stays short:
  Predicted paths: a.py, b/c.py      Test (loop): `python3 -m unittest tests.test_x -q`
  Profiles: rust                   (optional; default: by file extension, see localdev/policy.json)
  Read also: ../other-repo/docs    (optional extra READ-ONLY directories, at most 3)
  Run also: cargo clippy -p core   (optional extra commands; must fit the ceiling in localdev/policy.json)
  turns: 40
Every run gets: localdev/profiles/base.md + profiles for the task + the project's short architecture (.localdev/architecture.md or the first
400 words of docs/ARCHITECTURE.md), appended to the system prompt. Every run is logged to .work/localdev/runs.jsonl.

pack  context pack for a planner/auditor: the model proposes search queries and judges the hits (search/ask_code.py), code copies the excerpts
      verbatim into ONE file, so every path:line cite is valid by construction
bulk  extraction/summary over files into ONE output file
code  a narrow task in an isolated git worktree (.work/localdev/<id>/wt): the model edits only the predicted paths and may run only the test
      command; afterwards THIS script reruns the test, reverts anything outside the predicted paths and writes report.md. In code mode the model may commit inside its own branch localdev/<id>; push, reset, rebase and clean are never allowed.
All three run `claude -p` against the local Strata server with an EMPTY Claude config (no login, no hooks, no MCP), and print 1-3 lines.
Env: STRATA_URL, STRATA_KEY/ANTHROPIC_AUTH_TOKEN, STRATA_MODEL, CONTEXT (e.g. 128k), LOCALDEV_CMD (tests: replaces the claude call).
"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))]
from pipeline import gitx
from pipeline.configuration import (
    FAIL,
    GIT_SAFE_ENV,
    LOCAL_AGENT_TIMEOUT_S,
    LOCAL_MAX_TURNS,
    LONG_CMD_TIMEOUT_S,
    PASS,
    WORK_DIR,
)
from pipeline.util import run_capture
from pipeline.util import text_arg as text_arg  # re-exported: test_text_arg checks localdev.text_arg against local.text_arg
from search.strata import strata_key, strata_model, strata_url

from localmodel.localdev_pack import (
    DEF_RE as DEF_RE,
)
from localmodel.localdev_pack import (
    ID_RE as ID_RE,
)
from localmodel.localdev_pack import (
    _merge_windows as _merge_windows,
)
from localmodel.localdev_pack import (
    _pack_body as _pack_body,
)
from localmodel.localdev_pack import (
    _pack_hits as _pack_hits,
)
from localmodel.localdev_pack import (
    _pack_judge as _pack_judge,
)
from localmodel.localdev_pack import (
    _pack_log as _pack_log,
)
from localmodel.localdev_pack import (
    _pack_queries as _pack_queries,
)
from localmodel.localdev_pack import (
    _read_only_line as _read_only_line,
)
from localmodel.localdev_pack import (
    _read_only_prompt as _read_only_prompt,
)
from localmodel.localdev_pack import (
    cite_check as cite_check,
)
from localmodel.localdev_pack import (
    goal_identifiers as goal_identifiers,
)
from localmodel.localdev_pack import (
    identifier_hits as identifier_hits,
)
from localmodel.localdev_pack import (  # moved names, re-exported here (`X as X`) for the callers and tests of localmodel.localdev
    log_run as log_run,
)
from localmodel.localdev_pack import (
    pack_task as pack_task,
)
from localmodel.localdev_pack import (
    parse_json_obj as parse_json_obj,
)
from localmodel.localdev_pack import (
    rg_globs as rg_globs,
)
from localmodel.localdev_prompt import (  # moved names, re-exported here (`X as X`) for the callers and tests of localmodel.localdev
    LD_HOME as LD_HOME,
)
from localmodel.localdev_prompt import (
    TEST_PREFIX_KEYS as TEST_PREFIX_KEYS,
)
from localmodel.localdev_prompt import (
    _architecture_text as _architecture_text,
)
from localmodel.localdev_prompt import (
    _profile_names as _profile_names,
)
from localmodel.localdev_prompt import (
    command_ok as command_ok,
)
from localmodel.localdev_prompt import (
    load_policy as load_policy,
)
from localmodel.localdev_prompt import (
    parse_header as parse_header,
)
from localmodel.localdev_prompt import (
    system_prompt as system_prompt,
)

try:
    from search.localq import slot
except ImportError:
    import contextlib

    def slot(kind="job", timeout=None):
        return contextlib.nullcontext()


def sh(args, cwd, **kw):
    kw["env"] = dict(kw.get("env") or os.environ, **GIT_SAFE_ENV)
    return run_capture(args, cwd, **kw)


def _git(cwd, *args):
    return gitx.run(cwd, *args)


def ctx_tokens():
    c = os.environ.get("CONTEXT", "128k").lower()
    try:
        return int(c[:-1]) * 1024 if c.endswith("k") else int(c)
    except ValueError:  # a CONTEXT that is not a number falls back to the documented default
        return 65536


def run_agent(prompt, cwd, tools, allowed, max_turns=LOCAL_MAX_TURNS, timeout=LOCAL_AGENT_TIMEOUT_S, system=None, add_dirs=()):
    """-> dict(rc, turns, secs, reply). LOCALDEV_CMD (tests) runs instead of claude, with LOCALDEV_PROMPT in the env."""
    with slot("job"):  # at most LOCALQ_JOBS claude -p sessions on the local model at once
        return _run_agent(prompt, cwd, tools, allowed, max_turns, timeout, system, add_dirs)


def _run_agent(prompt, cwd, tools, allowed, max_turns, timeout, system, add_dirs):
    t0 = time.time()
    if os.environ.get("LOCALDEV_CMD"):
        p = sh(os.environ["LOCALDEV_CMD"], cwd, shell=True, env=dict(os.environ, LOCALDEV_PROMPT=prompt), timeout=timeout)  # noqa: S604  # LOCALDEV_CMD is an operator-set test hook  # nosec  # LOCALDEV_CMD is an operator-set test hook
        return {"rc": p.returncode, "turns": 0, "secs": round(time.time() - t0, 1), "reply": p.stdout[-300:]}
    m = strata_model()
    config_dir = tempfile.mkdtemp()
    env = dict(
        os.environ,
        CLAUDE_CONFIG_DIR=config_dir,
        ANTHROPIC_BASE_URL=strata_url(),
        ANTHROPIC_AUTH_TOKEN=strata_key(),
        ANTHROPIC_MODEL=m,
        ANTHROPIC_SMALL_FAST_MODEL=m,
        CLAUDE_CODE_MAX_CONTEXT_TOKENS=str(ctx_tokens()),
        CLAUDE_CODE_MAX_OUTPUT_TOKENS="4096",
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        DISABLE_TELEMETRY="1",
    )
    env.pop("ANTHROPIC_API_KEY", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(GIT_SAFE_ENV)
    cmd = [
        "claude",
        "-p",
        prompt,
        "--tools",
        tools,
        "--allowedTools",
        *allowed,
        "--permission-mode",
        "dontAsk",
        "--max-turns",
        str(max_turns),
        "--output-format",
        "json",
    ]
    if system:
        cmd += ["--append-system-prompt", system]
    for d in add_dirs:
        cmd += ["--add-dir", d]
    try:
        p = sh(cmd, cwd, env=env, timeout=timeout)
        rc, out = p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        rc, out = 124, ""
    finally:
        shutil.rmtree(config_dir, ignore_errors=True)
    info = {"rc": rc, "turns": None, "secs": round(time.time() - t0, 1), "reply": "", "subtype": None}
    try:
        j = json.loads(out)
        info.update(turns=j.get("num_turns"), reply=(j.get("result") or "")[:300], subtype=j.get("subtype"))
    except ValueError:
        info["reply"] = out[-300:]
    return info


def changed_files(cwd):
    p = _git(cwd, "status", "--porcelain", "-z", "-uall")  # -z: names are never quoted, entries end with NUL
    if p.returncode:
        return None
    out, items, i = [], p.stdout.split("\0"), 0
    while i < len(items):
        e = items[i]
        i += 1
        if len(e) > 3:
            out.append(e[3:])
        if e[:1] in ("R", "C") or e[1:2] in ("R", "C"):  # rename/copy: the old path is the next entry
            i += 1
    return sorted(out)


def _revert_strays(root, before, out):
    """Remove (untracked) or restore (tracked) everything the model touched besides OUT. -> the stray paths."""
    after = changed_files(root)
    stray = [] if before is None or after is None else [f for f in after if f not in before and f != out and not f.startswith(out + "/")]
    for f in stray:  # anything else the model touched is removed
        tracked = _git(root, "ls-files", "--error-unmatch", f).returncode == 0
        if tracked:
            _git(root, "checkout", "--", f)
        else:
            sh(["rm", "-rf", f], root)
    return stray


def read_only_task(a, kind):
    root = os.getcwd()
    out = os.path.relpath(os.path.abspath(a.out), root)
    if out.startswith(".."):
        sys.exit("localdev: --out must be inside the current directory")
    before = changed_files(root)
    prompt = _read_only_prompt(a, kind, out)
    allowed = ["Read", "Grep", "Glob", f"Edit(/{out})"]
    policy = load_policy()
    system, names = system_prompt(root, [kind], policy, explicit=getattr(a, "profile", None))
    res = run_agent(prompt, root, "Read,Grep,Glob,Edit,Write", allowed, max_turns=min(a.max_turns, policy["max_turns"]), system=system)
    stray = _revert_strays(root, before, out)
    ok, words, line = _read_only_line(a, kind, out, root, res)
    if stray:
        line += f" reverted-stray={stray}"
    print(line)
    log_run(root, {"mode": kind, "out": out, "ok": ok, "words": words, "turns": res["turns"], "secs": res["secs"], "profiles": names, "stray": stray})
    return 0 if ok else 1


def changed_vs(base, wt):
    """Paths that differ from the base commit: committed, staged, unstaged and untracked (bytecode excluded)."""
    tracked = _git(wt, "diff", "--name-only", "-z", base).stdout.split("\0")  # -z: no quoting of non-ASCII names
    untracked = _git(wt, "ls-files", "-z", "--others", "--exclude-standard").stdout.split("\0")
    return sorted({f for f in tracked + untracked if f and "__pycache__" not in f})


def _code_settings(a, hdr, policy, root):
    """Fill a.test / a.paths from the task header and check the commands and read dirs against the policy. -> (extra_cmds, read_dirs)."""
    a.test = a.test or hdr.get("test")
    a.paths = a.paths or hdr.get("paths")
    if not a.test or not a.paths:
        sys.exit("localdev: need a test command and predicted paths (flags or 'Predicted paths:' / 'Test (loop):' lines in the task file)")
    extra_cmds = [c.strip() for c in re.split(r"\s*;\s*", hdr.get("run_also", "")) if c.strip()]
    for c in [a.test, *extra_cmds]:
        if not command_ok(c, policy):
            sys.exit(f"localdev: command not allowed by localdev/policy.json: {c!r}")
    return extra_cmds, _read_also_dirs(hdr, root, policy)


def _read_also_dirs(hdr, root, policy):
    """The task's 'Read also' directories (absolute). Exits when there are too many or one does not exist."""
    read_dirs = [os.path.abspath(os.path.join(root, d.strip())) for d in hdr.get("read_also", "").split(",") if d.strip()]
    if len(read_dirs) > policy["max_read_also_dirs"] or any(not os.path.isdir(d) for d in read_dirs):
        sys.exit("localdev: 'Read also' has too many directories or one does not exist")
    return read_dirs


def _code_prompt(task_rel, task_paths, test):
    return (
        f"Do the task in {task_rel}. Edit only these paths: {', '.join(task_paths)}. Run exactly this test command to check your work: {test}\n"
        f"Never edit tests. When it passes you may `git add` and `git commit` your change here (this is your own branch). "
        f"Reply with one line: DONE or what blocks you."
    )


def _code_allowlist(task_paths, test, extra_cmds, policy):
    return [
        "Read",
        "Grep",
        "Glob",
        *[f"Edit(/{x})" for x in task_paths],
        f"Bash({test}:*)",
        "Bash(git status:*)",
        "Bash(git diff:*)",
        "Bash(git log:*)",
        *[f"Bash({g}:*)" for g in policy["code_mode_git"]],
        *[f"Bash({c}:*)" for c in extra_cmds],
    ]


def _revert_out_of_scope(base, wt, task_rel, task_paths):
    """Restore anything outside the predicted paths, committed or not. -> the reverted paths."""
    viol = []
    for f in changed_vs(base, wt):
        if f == task_rel or any(f == x or f.startswith(x.rstrip("/") + "/") for x in task_paths):
            continue
        viol.append(f)
        if _git(wt, "cat-file", "-e", f"{base}:{f}").returncode == 0:
            _git(wt, "checkout", base, "--", f)
        else:
            _git(wt, "rm", "-rf", "-q", "--cached", "--ignore-unmatch", f)
            sh(["rm", "-rf", f], wt)
    if _git(wt, "cat-file", "-e", f"{base}:{task_rel}").returncode != 0:  # the task copy is not part of the result
        _git(wt, "rm", "-q", "--cached", "--ignore-unmatch", task_rel)
    return viol


def _commit_leftovers(wt, cid, task_rel, task_paths):
    """Leave a clean branch ready to merge. -> True when a commit was made."""
    _git(wt, "add", "-A", "--", *task_paths)
    if _git(wt, "diff", "--cached", "--quiet").returncode == 0:
        return False
    c = _git(wt, "-c", "user.name=localdev", "-c", "user.email=localdev@local", "commit", "-qm", f"localdev {cid}: {os.path.basename(task_rel)}")
    return c.returncode == 0


def _code_report(rep, cid, verdict, branch, base, files, viol, test, t, res):
    with open(rep, "w", encoding="utf-8") as fh:
        fh.write(
            f"# localdev {cid}: {verdict}\nbranch {branch}, base {base[:10]}\nfiles: {files}\nreverted (outside the task paths): {viol}\n"
            f"test `{test}` exit {t.returncode}\nturns {res['turns']}, secs {res['secs']}\nagent said: {res['reply']}\n\n"
            f"## test output (tail)\n{(t.stdout + t.stderr)[-1500:]}\n"
        )


def _code_setup(a, root, wt, task_rel):
    """Read the task header and policy, copy the task file into WT, build the allowlist and system prompt. Returns (hdr, policy, task_paths, allowed, system, names, read_dirs)."""
    hdr = parse_header(Path(os.path.join(root, task_rel)).read_text(encoding="utf-8"))
    policy = load_policy()
    extra_cmds, read_dirs = _code_settings(a, hdr, policy, root)
    os.makedirs(os.path.dirname(os.path.join(wt, task_rel)), exist_ok=True)
    with open(os.path.join(wt, task_rel), "w", encoding="utf-8") as fh:
        fh.write(Path(os.path.join(root, task_rel)).read_text(encoding="utf-8"))
    task_paths = [x.strip() for x in a.paths.split(",") if x.strip()]
    allowed = _code_allowlist(task_paths, a.test, extra_cmds, policy)
    system, names = system_prompt(wt, [], policy, explicit=a.profile or hdr.get("profiles"), task_paths=task_paths)
    return hdr, policy, task_paths, allowed, system, names, read_dirs


def _code_test(test, wt):
    """Run the task test in WT (the authoritative run). A timeout or missing binary is a failed run with a message, not an error."""
    try:
        return sh(shlex.split(test), wt, timeout=LONG_CMD_TIMEOUT_S, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    except (subprocess.TimeoutExpired, OSError) as e:  # timeout or missing binary: a failed run with a report, not a traceback
        return subprocess.CompletedProcess(test, 1, stdout="", stderr=f"test run failed: {e}")


def _code_summary(root, cid, verdict, branch, wt, files, viol, t, res, rep):
    """Print the two result lines of a code task: verdict, files, test, turns, reverts; then branch and report."""
    test_state = "OK" if t.returncode == 0 else FAIL
    print(f"LOCALDEV code {verdict} id={cid} files={files} test={test_state} turns={res['turns']} secs={res['secs']}" + (f" reverted={viol}" if viol else ""))
    state = "committed" if verdict == PASS else "left as is for inspection"
    print(f"branch {branch} (worktree {wt}, {state})   report: {os.path.relpath(rep, root)}")


def code_task(a):
    """Run one code task in its own git worktree and branch: agent edits, test run, commit on PASS. Returns 0 on PASS, 1 otherwise."""
    root = os.path.abspath(a.repo)
    cid = a.id or time.strftime("%H%M%S")
    base_dir = os.path.join(root, WORK_DIR, "localdev", cid)
    wt = os.path.join(base_dir, "wt")
    branch = f"localdev/{cid}"
    os.makedirs(base_dir, exist_ok=True)
    p = _git(root, "worktree", "add", "-b", branch, wt, "HEAD")
    if p.returncode:
        sys.exit("localdev: git worktree failed (id already used?): " + p.stderr.strip()[:200])
    base = _git(wt, "rev-parse", "HEAD").stdout.strip()
    task_rel = os.path.relpath(os.path.abspath(a.task), root)
    try:  # every sys.exit below must not leave the worktree and branch behind
        hdr, policy, task_paths, allowed, system, names, read_dirs = _code_setup(a, root, wt, task_rel)
    except SystemExit:
        _git(root, "worktree", "remove", "--force", wt)
        _git(root, "branch", "-D", branch)
        raise
    res = run_agent(
        _code_prompt(task_rel, task_paths, a.test),
        wt,
        "Read,Grep,Glob,Edit,Write,Bash",
        allowed,
        max_turns=min(hdr.get("turns", a.max_turns), policy["max_turns"]),
        system=system,
        add_dirs=read_dirs,
    )
    viol = _revert_out_of_scope(base, wt, task_rel, task_paths)
    t = _code_test(a.test, wt)
    files = [f for f in changed_vs(base, wt) if f != task_rel]
    verdict = PASS if t.returncode == 0 and files else FAIL
    committed = _commit_leftovers(wt, cid, task_rel, task_paths) if verdict == PASS else False
    rep = os.path.join(base_dir, "report.md")
    _code_report(rep, cid, verdict, branch, base, files, viol, a.test, t, res)
    _code_summary(root, cid, verdict, branch, wt, files, viol, t, res, rep)
    log_run(
        root,
        {
            "mode": "code",
            "id": cid,
            "verdict": verdict,
            "files": files,
            "reverted": viol,
            "test_ok": t.returncode == 0,
            "turns": res["turns"],
            "secs": res["secs"],
            "profiles": names,
            "task": task_rel,
            "branch": branch,
            "committed": committed,
        },
    )
    return 0 if verdict == PASS else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("pack")
    p.add_argument("--out", required=True)
    p.add_argument("--goal", required=True)
    p.add_argument("--max-words", type=int, default=700)
    p.add_argument("--max-turns", type=int, default=30)
    p.add_argument("--profile")
    b = sub.add_parser("bulk")
    b.add_argument("--out", required=True)
    b.add_argument("--instruction", required=True)
    b.add_argument("--max-turns", type=int, default=30)
    b.add_argument("--profile")
    b.add_argument("inputs", nargs="+")
    c = sub.add_parser("code")
    c.add_argument("--task", required=True)
    c.add_argument("--test")
    c.add_argument("--profile")
    c.add_argument("--paths")
    c.add_argument("--id")
    c.add_argument("--repo", default=".")
    c.add_argument("--max-turns", type=int, default=30)
    g = sub.add_parser("log")
    g.add_argument("--last", type=int, default=10)
    a = ap.parse_args(argv)
    if a.mode == "log":
        fp = os.path.join(WORK_DIR, "localdev", "runs.jsonl")
        rows = []
        if os.path.exists(fp):
            with open(fp, encoding="utf-8") as fh:
                rows = [json.loads(line) for line in fh]
        for r in rows[-a.last :]:
            print(
                f"{r['ts']} {r['mode']:<5} {r.get('verdict') or ('OK' if r.get('ok') else 'FAILED'):<6} turns={r.get('turns')} secs={r.get('secs')} profiles={','.join(r.get('profiles', []))} {r.get('task') or r.get('out', '')}"
            )
        print(f"{len(rows)} runs logged")
        return 0
    from search.strata import strata_up

    if not strata_up():
        print(f"skipped: local model down or off ({a.mode}); local-model steps are optional")
        return 0
    if a.mode == "code":
        return code_task(a)
    return pack_task(a) if a.mode == "pack" else read_only_task(a, a.mode)


if __name__ == "__main__":
    sys.exit(main())
