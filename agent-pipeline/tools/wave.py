#!/usr/bin/env python3
"""Pure-Python wave driver entry point; the code and the usage text live in pipeline/cli_wave.py."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if __name__ == "__main__":
    from functools import partial
    from io import TextIOWrapper
    from pathlib import Path

    # the live log tee reads what the run prints: each line must reach it at once, not at exit (-I ignores PYTHONUNBUFFERED);
    # a stdout that is not a text stream (a test's StringIO) has no line buffering to set
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(line_buffering=True)

    from pipeline import (
        blocked_notice,  # the notify port of a final block: the one blocked message of the run's feature folder
        driver_reexec,  # the restart of the driver on changed tools: only a real run may replace its process
        fixer_hook,  # the fixer runner of a paused run
        fixer_launch,  # the fixer pause hook of a run: the child driver under supervise, or None to run in process
        install_gate,  # an install sync writes the tools only while no driver uses them
        live_log,  # the tee of a run's output into its live log file (the run notice opens it for the first process)
        routed_session,  # the composition root: only a real run builds the routed session (Mistral for the routed roles)
        run_notice,  # the start and end message of every driver run; the composition root gives the real post and secrets path
        vibe_sign_in,  # the browser sign-in of Mistral Vibe: only a real run renews the user's token
    )
    from pipeline.backlog_send import http_post
    from pipeline.cli_feature import add_feature_command
    from pipeline.cli_wave import main
    from pipeline.configuration import BACKLOG_SECRETS_PATH, EARLY_PLAN_SUBCOMMAND, ENV_AGENT_SESSION, ENV_DRIVER_RUN, EXIT_BLOCKED, WAVE_MODES
    from pipeline.configuration.errors import ConfigError
    from pipeline.overload_wait import Host

    os.environ[ENV_DRIVER_RUN] = "1"  # gates and script steps of this run are not held to the agent cap; sessions drop it

    tools_baseline = driver_reexec.start_baseline()  # what this process loaded: the parent of a driver restarts before a fixer run when a sync changed it
    secrets_path = Path.home() / BACKLOG_SECRETS_PATH

    def send_of(work_dir: str):
        return run_notice.make_notice_sender(work_dir, secrets_path, http_post)

    def quiet_of(work_dir: str):
        return run_notice.make_notice_sender(work_dir, secrets_path, http_post, quiet=True)

    def run_driver() -> int:
        args = sys.argv[1:]
        notify = blocked_notice.blocked_notifier(args, os.environ, send_of, quiet_of)
        make_fixer = install_gate.held_during(
            fixer_hook.run_fixer_in,
            changed=lambda: driver_reexec.tools_changed_since(tools_baseline),
            restart=lambda: driver_reexec.replace_process(sys.argv, os.environ),
        )
        supervised = fixer_launch.launch(args, sys.argv[0], os.environ, notify=notify, make_fixer=make_fixer)
        if supervised is not None:
            return supervised
        early = args[:1] == [EARLY_PLAN_SUBCOMMAND]  # a child of a driver that holds the gate
        runs = args[:1] and args[0] in WAVE_MODES and fixer_launch.DRY_RUN_FLAG not in args
        if (runs or early) and install_gate.enter(queue=not (early or os.environ.get(ENV_AGENT_SESSION))):
            driver_reexec.replace_process(sys.argv, os.environ)  # the tools changed after this process loaded them
        code = main(
            extra_commands=(add_feature_command,),
            session=partial(routed_session.session, sign_in=vibe_sign_in.kept),
            host=Host(),
            reexec=driver_reexec.replace_process,
        )
        if code == EXIT_BLOCKED:  # the fixer off: no supervise reports the block, so this run does
            notify()
        return code

    def run_or_refuse() -> int:
        """run_driver; a wrong settings file ends the run with its message, not with a traceback."""
        try:
            return run_driver()
        except ConfigError as e:
            print(f"wave: {e}", file=sys.stderr)
            return 2

    sys.exit(
        run_notice.driver_run(
            sys.argv[1:],
            os.environ,
            run_or_refuse,
            send_of,
            run_notice.utc_now,
            live=live_log.tee_output,
        )
    )
