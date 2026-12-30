"""plan.py and wave.py write each output line at once: a reader of the pipe (the live log, the loop log) sees it while the program still runs."""

import os
import select
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
READ_S = 30  # guard only: a line that stays in the buffer fails the test instead of hanging it
# the real entry file in a child whose command is a fake: it prints one line, then waits until stdin closes
CHILD = """
import importlib, runpy, sys
sys.path.insert(0, {tools!r})
def main(*args, **kwargs):
    print("a line of the run")
    sys.stdin.read()
    return 0
importlib.import_module({module!r}).main = main
sys.argv = [{entry!r}, "--help"]
runpy.run_path({entry!r}, run_name="__main__")
"""


class LineBufferingTest(unittest.TestCase):
    def test_a_line_is_out_while_the_program_still_runs(self):
        for entry, module in (("plan.py", "pipeline.cli_plan"), ("wave.py", "pipeline.cli_wave")):
            with self.subTest(entry=entry), tempfile.TemporaryDirectory() as d:
                code = CHILD.format(tools=TOOLS, module=module, entry=os.path.join(TOOLS, entry))
                with subprocess.Popen([sys.executable, "-I", "-c", code], cwd=d, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as p:
                    self.addCleanup(p.kill)
                    assert p.stdout is not None and p.stdin is not None
                    ready, _, _ = select.select([p.stdout], [], [], READ_S)
                    self.assertTrue(ready, "no line before the end of the run")
                    self.assertEqual(p.stdout.readline(), "a line of the run\n")
                    self.assertIsNone(p.poll())
                    p.stdin.close()


if __name__ == "__main__":
    unittest.main()
