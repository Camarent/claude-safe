#!/usr/bin/env python3
"""Pure-Python wave driver entry point; the code and the usage text live in pipeline/cli_wave.py."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if __name__ == "__main__":
    from pipeline import (
        pipeline_moved,  # the restart of a moved pipeline: the running interpreter and script, injected here
        routed_session,  # the composition root: only a real run builds the routed session (Mistral for the routed roles)
    )
    from pipeline.cli_feature import add_feature_command
    from pipeline.cli_wave import main

    restart = pipeline_moved.restarter(sys.executable, sys.orig_argv, sys.argv[0])
    sys.exit(main(extra_commands=(add_feature_command,), session=routed_session.session, restart=restart))
