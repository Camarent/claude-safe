#!/usr/bin/env python3
"""Thin plan entry point; the code and the usage text live in pipeline/cli_plan.py."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if __name__ == "__main__":
    from io import TextIOWrapper
    from pathlib import Path

    # the loop reads the planner's output from its log while the planner runs: each line must reach it at once, not at exit (see wave.py)
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(line_buffering=True)

    from pipeline import (
        routed_session,  # the composition root: only a real run builds the routed session (Mistral for the routed roles)
        run_notice,  # the end message of every plan run; the composition root gives the real post and secrets path
    )
    from pipeline.backlog_send import http_post
    from pipeline.cli_plan import main
    from pipeline.configuration import BACKLOG_SECRETS_PATH
    from pipeline.overload_wait import Host

    secrets_path = Path.home() / BACKLOG_SECRETS_PATH
    sys.exit(
        run_notice.planner_run(
            sys.argv[1:],
            lambda: main(session=routed_session.session, host=Host()),
            lambda work_dir: run_notice.make_notice_sender(work_dir, secrets_path, http_post),
            run_notice.utc_now,
            environ=os.environ,
        )
    )
