"""This repo turns early planning on. Kept apart: it reads the repo-root pipeline.json, which a bare copy of agent-pipeline lacks."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import EARLY_PLAN_SETTING, project
from repo_layout import repo_root


class RepoEarlyPlanSetting(unittest.TestCase):
    def test_this_repo_turns_early_planning_on(self):
        self.assertIs(project(str(repo_root(__file__))).get(EARLY_PLAN_SETTING), True)


if __name__ == "__main__":
    unittest.main()
