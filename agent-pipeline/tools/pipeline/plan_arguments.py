"""The argument parser of cs-plan and the special options of its commands."""

import argparse

from .plan_refusal import told


class RemovedWave(argparse.Action):
    """Hidden `task --wave W` (also a batch `wave` key): the option is gone, so it only refuses and names --depends."""

    def __call__(self, parser, _namespace, _values, _option_string=None):
        parser.error("--wave is removed: order the task with --depends N,M instead")


class MoreLines(argparse.Action):
    """`task --test CMD`, given again: one more Test line, never a silent replacement of the first."""

    def __call__(self, _parser, namespace, values, _option_string=None):
        setattr(namespace, self.dest, "\n".join(filter(None, [getattr(namespace, self.dest), values])))


class PlanParser(argparse.ArgumentParser):
    """The parser of cs-plan and of its commands: arguments it cannot place are most often a value the shell split, so it says how to pass one."""

    def error(self, message):
        super().error(told(message, "arguments") if message.startswith("unrecognized arguments") else message)
