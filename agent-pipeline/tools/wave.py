#!/usr/bin/env python3
"""Pure-Python wave driver entry point; the code and the usage text live in pipeline/cli_wave.py."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if __name__ == "__main__":
    from io import TextIOWrapper
    from pathlib import Path

    # the live log tee reads what the run prints: each line must reach it at once, not at exit (-I ignores PYTHONUNBUFFERED);
    # a stdout that is not a text stream (a test's StringIO) has no line buffering to set
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(line_buffering=True)

    from pipeline import (
        fixer_launch,  # the fixer pause hook of a run: the child driver under supervise, or None to run in process
        live_log,  # the tee of a run's output into its live log file (the run notice opens it for the first process)
        routed_session,  # the composition root: only a real run builds the routed session (Mistral for the routed roles)
        run_notice,  # the start and end message of every driver run; the composition root gives the real post and secrets path
    )
    from pipeline.backlog_send import http_post
    from pipeline.cli_feature import add_feature_command
    from pipeline.cli_wave import main
    from pipeline.configuration import BACKLOG_SECRETS_PATH, ENV_DRIVER_RUN
    from pipeline.overload_wait import Host

    os.environ[ENV_DRIVER_RUN] = "1"  # gates and script steps of this run are not held to the agent cap; sessions drop it

    def run_driver() -> int:
        supervised = fixer_launch.launch(sys.argv[1:], sys.argv[0], os.environ)
        if supervised is not None:
            return supervised
        return main(extra_commands=(add_feature_command,), session=routed_session.session, host=Host())

    secrets_path = Path.home() / BACKLOG_SECRETS_PATH
    sys.exit(
        run_notice.driver_run(
            sys.argv[1:],
            os.environ,
            run_driver,
            lambda work_dir: run_notice.make_notice_sender(work_dir, secrets_path, http_post),
            run_notice.utc_now,
            live=live_log.tee_output,
        )
    )
