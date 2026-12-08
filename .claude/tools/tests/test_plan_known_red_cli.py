"""cs-plan run --known-red: a repeatable option that lands on the args namespace as known_red (a list, default empty); cmd_run passes that namespace unchanged to red_base_block. Pins: two options parse to their ids, no option gives [], and the namespace reaches red_base_block as given."""

import os
import sys
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_plan

RUN_ARGS = ["run", "--feature", "f", "--prompt-file", "p.md"]


class KnownRedCliTest(unittest.TestCase):
    def test_two_known_red_options_parse_to_list(self) -> None:
        a = cli_plan.build().parse_args([*RUN_ARGS, "--known-red", "a::b", "--known-red", "c"])
        self.assertEqual(a.known_red, ["a::b", "c"])

    def test_no_known_red_option_gives_empty_list(self) -> None:
        a = cli_plan.build().parse_args(RUN_ARGS)
        self.assertEqual(a.known_red, [])

    def test_cmd_run_passes_namespace_unchanged_to_red_base_block(self) -> None:
        a = cli_plan.build().parse_args([*RUN_ARGS, "--known-red", "a::b"])
        seen = []

        def fake_red_base_block(args):
            seen.append(args)
            return ""

        with (
            mock.patch.object(cli_plan, "_preflight_model"),
            mock.patch.object(cli_plan, "dirty_block", return_value=""),
            mock.patch.object(cli_plan, "red_base_block", side_effect=fake_red_base_block),
            mock.patch.object(cli_plan, "run", return_value=0) as run_stub,
        ):
            rc = cli_plan.cmd_run(a)
        self.assertEqual(rc, 0)
        self.assertIs(seen[0], a)
        self.assertEqual(seen[0].known_red, ["a::b"])
        run_stub.assert_called_once_with(a)


if __name__ == "__main__":
    unittest.main()
