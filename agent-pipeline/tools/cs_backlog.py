#!/usr/bin/env python3
"""cs-backlog: add, list, count again, close and block the entries of the backlog.md file of the main checkout, and pause or resume the backlog.md loop.

    cs-backlog add --kind K --problem TEXT --done TEXT [--src S ...] [--repo R]    print the new entry line; with --pipeline, --detail TEXT in place of --src
    cs-backlog seen ID [--cost USD] [--minutes M] [--src S ...] [--repo R]        the problem of ID was met again: add what it cost this time
    cs-backlog list [--repo R]                                                    open, blocked and unparsed lines
    cs-backlog close ID [--repo R]                                                remove the entry ID
    cs-backlog block ID --why TEXT [--repo R]                                     hold the entry ID back from a batch
    cs-backlog block ID --clear [--repo R]                                        release the entry ID
    cs-backlog pause | resume [--repo R]                                          set or clear the loop's pause flag
    cs-backlog queue-feature --problem TEXT --done TEXT --prompt-file PATH [--repo R]   file a feature with its brief (relative to the repo); lead only, refused in a batch
    cs-backlog run ID... [--repo R]                                               run the chosen entries as one batch through the loop, under the loop lock

--repo defaults to the main checkout of the current directory, so a worktree writes to the main checkout's file.
--pipeline, in place of --repo, names the project the pipeline is built in: a fault of the pipeline goes there from any project.
That backlog may be public: --src and a text (--detail too) that names this project are refused, and the entry says only that another project filed it.
The batch name comes from the ENV_BACKLOG_BATCH variable: with it, the origin of an added entry is project@batch.
run takes its ports from the port builder that main is given; without one it refuses."""

import argparse
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir
from pipeline.backlog_file import BacklogError, BacklogStore, backlog_store, main_checkout, pipeline_project, pipeline_store, render_line
from pipeline.backlog_ports import LoopPorts
from pipeline.backlog_state import LoopState
from pipeline.backlog_wake import WakeSettings, run_chosen
from pipeline.configuration import BACKLOG_DETAIL_MAX, BACKLOG_DONE_MAX, BACKLOG_ENTRY_GUIDE, BACKLOG_KINDS, BACKLOG_PROBLEM_MAX, ENV_BACKLOG_BATCH


def _repo(repo_arg: str | None, pipeline: bool, cwd: Path, environ: Mapping[str, str]) -> Path:
    """-> the pipeline project for --pipeline, the repo named by --repo (relative to cwd), else the main checkout of cwd."""
    if pipeline:
        return pipeline_project(environ)
    if repo_arg is None:
        return main_checkout(cwd)
    return (cwd / repo_arg).resolve()


def _store(repo: Path, environ: Mapping[str, str]) -> BacklogStore:
    return backlog_store(repo, environ)


def _add(args: argparse.Namespace, repo: Path, environ: Mapping[str, str]) -> None:
    store = _store(repo, environ)
    if args.pipeline:
        _refuse_src(args)
        store = pipeline_store(args.cwd, environ, (args.problem, args.done, args.detail))
    elif args.detail:
        raise BacklogError("--detail goes with --pipeline only: here put the evidence in a file and name it with --src")
    entry = store.add(args.kind, args.problem, args.done, args.src or [], args.detail)
    print(render_line(entry))


def _refuse_src(args: argparse.Namespace) -> None:
    if args.src:
        raise BacklogError(
            "--pipeline takes no --src: that backlog may be public, and a source is a path of this project. Put the evidence of a new entry in --detail"
        )


def _seen(args: argparse.Namespace, repo: Path, environ: Mapping[str, str]) -> None:
    if args.pipeline:
        _refuse_src(args)
    print(render_line(_store(repo, environ).seen(args.id, args.cost, args.minutes, args.src or [])))


def _queue_feature(args: argparse.Namespace, repo: Path, environ: Mapping[str, str]) -> None:
    if environ.get(ENV_BACKLOG_BATCH):
        raise BacklogError(f"queue-feature is refused in a batch ({ENV_BACKLOG_BATCH} is set): a loop session never queues a feature, nothing written")
    entry = _store(repo, environ).add_feature(args.problem, args.done, args.prompt_file, repo)
    print(render_line(entry))


def _list(_args: argparse.Namespace, repo: Path, environ: Mapping[str, str]) -> None:
    store = _store(repo, environ)
    print("open:")
    for entry in store.entries():
        print(render_line(entry))
    print("blocked:")
    for entry in store.entries(include_blocked=True):
        if entry.blocked is not None:
            print(f"{entry.id} blocked: {entry.blocked} | {entry.problem}")
    print("unparsed:")
    for line in store.unparsed():
        print(line.rstrip("\n"))


def _close(args: argparse.Namespace, repo: Path, environ: Mapping[str, str]) -> None:
    _store(repo, environ).close(args.id)
    print(f"closed {args.id}")


def _block(args: argparse.Namespace, repo: Path, environ: Mapping[str, str]) -> None:
    store = _store(repo, environ)
    if args.clear:
        store.unblock(args.id)
        print(f"released {args.id}")
    else:
        store.block(args.id, args.why)
        print(f"blocked {args.id}")


def _run(args: argparse.Namespace, repo: Path, _environ: Mapping[str, str]) -> None:
    if args.build is None:
        raise BacklogError("cs-backlog run has no ports to run with: refused, nothing ran")
    ports, settings = args.build(repo)
    run_chosen(repo, args.ids, ports, settings)


def _pause(_args: argparse.Namespace, repo: Path, _environ: Mapping[str, str]) -> None:
    LoopState(repo).pause()
    print("paused")


def _resume(_args: argparse.Namespace, repo: Path, _environ: Mapping[str, str]) -> None:
    LoopState(repo).resume()
    print("resumed")


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Add, list, close and block backlog.md entries; pause or resume the backlog.md loop.", allow_abbrev=False)
    subs = ap.add_subparsers(dest="command", required=True)

    def command(name: str, handler, help_text: str) -> argparse.ArgumentParser:
        sub = subs.add_parser(name, help=help_text, allow_abbrev=False)
        where = sub.add_mutually_exclusive_group()
        where.add_argument("--pipeline", action="store_true", help="use the project the pipeline is built in")
        where.add_argument(
            "--repo", default=None, metavar="R", help="repo whose backlog file or loop state to use (default: the main checkout of the current directory)"
        )
        sub.set_defaults(run=handler)
        return sub

    add = command("add", _add, "file a new open entry")
    add.formatter_class = argparse.RawDescriptionHelpFormatter  # the default one breaks the path at a hyphen
    add.description = f"File a new open entry.\nA planner acts on it with nobody to ask. Read first:\n{BACKLOG_ENTRY_GUIDE}"
    add.add_argument("--kind", required=True, choices=BACKLOG_KINDS, help="the kind of the entry")
    add.add_argument("--problem", required=True, help=f"what goes wrong, where and when, in one line of at most {BACKLOG_PROBLEM_MAX} characters")
    add.add_argument("--done", required=True, help=f"the check that is false today and proves the fix, in one line of at most {BACKLOG_DONE_MAX} characters")
    add.add_argument("--src", action="append", metavar="S", help="a file with the evidence and every detail that does not fit above; repeat for each")
    add.add_argument(
        "--detail",
        default="",
        metavar="TEXT",
        help=f"with --pipeline, in place of --src: the evidence in words, in one line of at most {BACKLOG_DETAIL_MAX} characters, "
        "with no project name, path or data",
    )

    seen = command("seen", _seen, "count an open problem that was met again")
    seen.add_argument("id", metavar="ID", help="the entry id, for example L3")
    seen.add_argument("--cost", type=float, default=0.0, metavar="USD", help="what it cost this time, in USD")
    seen.add_argument("--minutes", type=int, default=0, metavar="M", help="the minutes it took this time")
    seen.add_argument("--src", action="append", metavar="S", help="a source that shows it; repeat for each")

    queue_feature = command("queue-feature", _queue_feature, "file a feature with its own brief; the lead only")
    queue_feature.add_argument("--problem", required=True, help="the feature, in one line")
    queue_feature.add_argument("--done", required=True, help="what done looks like, in one line")
    queue_feature.add_argument("--prompt-file", required=True, metavar="PATH", help="the brief of the feature, relative to the repo or absolute inside it")

    command("list", _list, "show the open, blocked and unparsed lines")

    close = command("close", _close, "remove an entry")
    close.add_argument("id", metavar="ID", help="the entry id, for example L3")

    block = command("block", _block, "hold an entry back from a batch, or release it")
    block.add_argument("id", metavar="ID", help="the entry id, for example L3")
    action = block.add_mutually_exclusive_group(required=True)
    action.add_argument("--why", metavar="TEXT", help="the reason the entry is held back")
    action.add_argument("--clear", action="store_true", help="release the entry")

    run_sub = command("run", _run, "run the chosen entries as one batch through the loop, under the loop lock")
    run_sub.add_argument("ids", nargs="+", metavar="ID", help="the entry ids to run, for example L3 L4; each once")

    command("pause", _pause, "stop the loop from starting a batch")
    command("resume", _resume, "let the loop start batches again")
    return ap


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    build: Callable[[Path], tuple[LoopPorts, WakeSettings]] | None = None,
) -> int:
    """Run one cs-backlog command. BUILD gives the loop ports and settings of a repo for run; without it run refuses. -> 0 on success; 1 and a reason on stderr when the store or a run refuses the change."""
    args = _parser().parse_args(argv)
    args.build, args.cwd = build, cwd or Path.cwd()
    environ = os.environ if environ is None else environ
    try:
        args.run(args, _repo(args.repo, args.pipeline, args.cwd, environ), environ)
    except BacklogError as err:
        print(str(err), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    from cs_backlog_loop import real_ports  # the real ports of the loop tool: passed to main from this block only

    sys.exit(main(sys.argv[1:], build=real_ports))
