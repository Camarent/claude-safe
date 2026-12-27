"""Shared by the CI drift and gate-list tests: a scratch project with a pipeline.json and a ci.yml, and this repo's own pipeline.json."""

import json
import os

from tests.support.tmpdirs import tracked_mkdtemp

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))


def make(cfg, ci):
    d = tracked_mkdtemp()
    with open(os.path.join(d, "pipeline.json"), "w") as f:
        json.dump(cfg, f)
    os.makedirs(os.path.join(d, ".github", "workflows"))
    with open(os.path.join(d, ".github", "workflows", "ci.yml"), "w") as f:
        f.write(ci)
    return d


def repo_cfg():
    with open(os.path.join(REPO, "pipeline.json"), encoding="utf-8") as f:
        return json.load(f)
