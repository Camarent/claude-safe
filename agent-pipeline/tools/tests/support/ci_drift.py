"""Shared by the CI drift and gate-list tests: a scratch project with a pipeline.local.json and a ci.yml, this repo's own pipeline.json, and the check steps of its dev script."""

import json
import os
import re

from pipeline.configuration.project_file import read_internal
from tests.support.tmpdirs import tracked_mkdtemp

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))


def make(cfg, ci):
    d = tracked_mkdtemp()
    with open(os.path.join(d, "pipeline.local.json"), "w") as f:
        json.dump(cfg, f)
    os.makedirs(os.path.join(d, ".github", "workflows"))
    with open(os.path.join(d, ".github", "workflows", "ci.yml"), "w") as f:
        f.write(ci)
    return d


def repo_cfg():
    """-> the settings of this repo's pipeline.json in the internal names."""
    with open(os.path.join(REPO, "pipeline.json"), encoding="utf-8") as f:
        return read_internal(f.read())


def check_steps(dev_text):
    """-> [dev.sh subcommand] of the check_steps list in DEV_TEXT, which `scripts/dev.sh check` runs here and in CI."""
    listed = re.search(r"^check_steps=\(([^)]*)\)", dev_text, re.MULTILINE)
    if listed is None or 'check) run_steps "${check_steps[@]}"' not in dev_text:
        raise AssertionError("scripts/dev.sh check does not run check_steps")
    return listed[1].split()
