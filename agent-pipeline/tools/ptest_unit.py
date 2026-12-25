"""Run unittest discovery for one test file with the tools folder on sys.path, as pytest does (pytest's pythonpath setting).

usage: python3 -I ptest_unit.py TOOLS_DIR discover -s . -p PATTERN

ptest runs each test file alone in a child process with -I, which drops the script directory from sys.path. A test that imports a
sibling module with no path insert of its own then fails under ptest but passes under pytest. This script puts TOOLS_DIR first, then
hands the remaining arguments to unittest.main, so both runners see the same import path.
"""

import sys
import unittest


def main(argv):
    """Put argv[1] (the tools folder) first on sys.path, then run unittest.main on the rest of argv. -> the process exit code."""
    tools_dir = argv[1]
    sys.path.insert(0, tools_dir)
    program = unittest.main(module=None, argv=["unittest", *argv[2:]], exit=False)
    if program.result.testsRun == 0:  # a file that collects no TestCase passes unittest silently: its tests never ran
        print("ptest: 0 tests ran: the file holds no unittest.TestCase test (pytest-only functions do not run here)", file=sys.stderr)
        return 1
    return 0 if program.result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
