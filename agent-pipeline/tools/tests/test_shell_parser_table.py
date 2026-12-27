"""One command table run through every present command splitter, so the differences between them show in the cells.

Each cell is the present result of one splitter: a list of the pieces it cuts the command into (a token list is joined with one space,
a (text, mask) pair keeps its text), or `raise <Error>` when the splitter raises. The test is green on the current code; a changed cell is a changed splitter.
"""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

import cmd_guard
from localmodel import safeshell
from pipeline import prepare_checks, shellwords, vibe_brace


def _text(piece):
    """-> the text of one piece: a (text, mask) pair keeps its text, a token list is joined with one space."""
    if isinstance(piece, tuple):
        piece = piece[0]
    if isinstance(piece, list):
        piece = " ".join(piece)
    return piece


def _cell(split, cmd):
    """-> the pieces of CMD as SPLIT cuts them, or `raise <Error>` when SPLIT raises ValueError."""
    try:
        pieces = split(cmd)
    except ValueError as err:
        return f"raise {type(err).__name__}"
    return [_text(piece) for piece in pieces]


SPLITTERS = {
    "shellwords.split_commands": shellwords.split_commands,
    "shellwords.segments_of": shellwords.segments_of,
    "cmd_guard.unquoted_segments": cmd_guard.unquoted_segments,
    "safeshell._simple_commands": safeshell._simple_commands,
    "prepare_checks._segments": prepare_checks._segments,
    "vibe_brace.shell_commands": vibe_brace.shell_commands,
}

# (what the row probes, the command, {splitter name: its present cell})
TABLE: list[tuple[str, str, dict[str, object]]] = [
    (
        "quoted pipe",
        'grep "a|b" f',
        {
            "shellwords.split_commands": ['grep "a|b" f'],
            "shellwords.segments_of": ['grep "a|b" f'],
            "cmd_guard.unquoted_segments": ['grep "a|b" f'],
            "safeshell._simple_commands": ["grep a|b f"],
            "prepare_checks._segments": ["grep a|b f"],
            "vibe_brace.shell_commands": ['grep "a|b" f'],
        },
    ),
    (
        "single-quoted semicolon",
        "echo 'a;b' f",
        {
            "shellwords.split_commands": ["echo 'a;b' f"],
            "shellwords.segments_of": ["echo 'a;b' f"],
            "cmd_guard.unquoted_segments": ["echo 'a;b' f"],
            "safeshell._simple_commands": ["echo a;b f"],
            "prepare_checks._segments": ["echo a;b f"],
            "vibe_brace.shell_commands": ["echo 'a;b' f"],
        },
    ),
    (
        "double-quoted semicolon",
        'echo "a;b" f',
        {
            "shellwords.split_commands": ['echo "a;b" f'],
            "shellwords.segments_of": ['echo "a;b" f'],
            "cmd_guard.unquoted_segments": ['echo "a;b" f'],
            "safeshell._simple_commands": ["echo a;b f"],
            "prepare_checks._segments": ["echo a;b f"],
            "vibe_brace.shell_commands": ['echo "a;b" f'],
        },
    ),
    (
        "single-quoted and-and",
        "echo 'a && b' f",
        {
            "shellwords.split_commands": ["echo 'a && b' f"],
            "shellwords.segments_of": ["echo 'a && b' f"],
            "cmd_guard.unquoted_segments": ["echo 'a && b' f"],
            "safeshell._simple_commands": ["echo a && b f"],
            "prepare_checks._segments": ["echo a && b f"],
            "vibe_brace.shell_commands": ["echo 'a && b' f"],
        },
    ),
    (
        "double-quoted and-and",
        'echo "a && b" f',
        {
            "shellwords.split_commands": ['echo "a && b" f'],
            "shellwords.segments_of": ['echo "a && b" f'],
            "cmd_guard.unquoted_segments": ['echo "a && b" f'],
            "safeshell._simple_commands": ["echo a && b f"],
            "prepare_checks._segments": ["echo a && b f"],
            "vibe_brace.shell_commands": ['echo "a && b" f'],
        },
    ),
    (
        "escaped quote then semicolon",
        'echo a\\"b; ls',
        {
            "shellwords.split_commands": ['echo a\\"b', " ls"],
            "shellwords.segments_of": ['echo a\\"b', "ls"],
            "cmd_guard.unquoted_segments": ['echo a\\"b', " ls"],
            "safeshell._simple_commands": ['echo a"b', "ls"],
            "prepare_checks._segments": ['echo a"b', "ls"],
            "vibe_brace.shell_commands": ['echo a\\"b', " ls"],
        },
    ),
    (
        "comment holding semicolon",
        "ls # a; b",
        {
            "shellwords.split_commands": ["ls # a; b"],
            "shellwords.segments_of": ["ls # a; b"],
            "cmd_guard.unquoted_segments": ["ls # a; b"],
            "safeshell._simple_commands": ["ls # a ; b"],
            "prepare_checks._segments": ["ls # a ; b"],
            "vibe_brace.shell_commands": ["ls # a; b"],
        },
    ),
    (
        "descriptor redirect 2>&1",
        "make 2>&1",
        {
            "shellwords.split_commands": ["make 2>&1"],
            "shellwords.segments_of": ["make 2>&1"],
            "cmd_guard.unquoted_segments": ["make 2>&1"],
            "safeshell._simple_commands": ["make 2 >& 1"],
            "prepare_checks._segments": ["make"],
            "vibe_brace.shell_commands": ["make 2>&1"],
        },
    ),
    (
        "input descriptor dup <&3",
        "make <&3",
        {
            "shellwords.split_commands": ["make <&3"],
            "shellwords.segments_of": ["make <&3"],
            "cmd_guard.unquoted_segments": ["make <&3"],
            "safeshell._simple_commands": ["make <& 3"],
            "prepare_checks._segments": ["make"],
            "vibe_brace.shell_commands": ["make <&3"],
        },
    ),
    (
        "bash &> redirect",
        "make &>o",
        {
            "shellwords.split_commands": ["make &>o"],
            "shellwords.segments_of": ["make &>o"],
            "cmd_guard.unquoted_segments": ["make &>o"],
            "safeshell._simple_commands": ["make &> o"],
            "prepare_checks._segments": ["make &> o"],
            "vibe_brace.shell_commands": ["make &>o"],
        },
    ),
    (
        "newline",
        "ls\nrm x",
        {
            "shellwords.split_commands": ["ls", "rm x"],
            "shellwords.segments_of": ["ls", "rm x"],
            "cmd_guard.unquoted_segments": ["ls", "rm x"],
            "safeshell._simple_commands": ["ls", "rm x"],
            "prepare_checks._segments": ["ls", "rm x"],
            "vibe_brace.shell_commands": ["ls", "rm x"],
        },
    ),
    (
        "command substitution in double quotes",
        'echo "$(a; b)"',
        {
            "shellwords.split_commands": ['echo "$(a', ' b)"'],
            "shellwords.segments_of": ['echo "$(a', "b", '"'],
            "cmd_guard.unquoted_segments": ['echo "$(a', ' b)"'],
            "safeshell._simple_commands": "raise ValueError",
            "prepare_checks._segments": ['echo "$(a', "b", '"'],
            "vibe_brace.shell_commands": ['echo "$(a', ' b)"'],
        },
    ),
    (
        "backtick body",
        "echo `a; b`",
        {
            "shellwords.split_commands": ["echo `a", " b`"],
            "shellwords.segments_of": ["echo", "a", "b"],
            "cmd_guard.unquoted_segments": ["echo `a", " b`"],
            "safeshell._simple_commands": ["echo `a", "b`"],
            "prepare_checks._segments": ["echo `a", "b`"],  # task-35: the gate cut set (GATE_CUT_RE) cuts at `;`, not at backticks
            "vibe_brace.shell_commands": ["echo `a", " b`"],
        },
    ),
    (
        "heredoc",
        "cat <<EOF\nx; y\nEOF\nls",
        {
            "shellwords.split_commands": ["cat <<EOF", "x", " y", "EOF", "ls"],
            "shellwords.segments_of": ["cat <<EOF", "x", "y", "EOF", "ls"],
            "cmd_guard.unquoted_segments": ["cat <<EOF", "ls"],
            "safeshell._simple_commands": ["cat << EOF", "x", "y", "EOF", "ls"],
            "prepare_checks._segments": ["cat", "x", "y", "EOF", "ls"],
            "vibe_brace.shell_commands": ["cat <<EOF", "x", " y", "EOF", "ls"],
        },
    ),
    (
        "or-or",
        "a || b",
        {
            "shellwords.split_commands": ["a ", " b"],
            "shellwords.segments_of": ["a", "b"],
            "cmd_guard.unquoted_segments": ["a ", " b"],
            "safeshell._simple_commands": ["a", "b"],
            "prepare_checks._segments": ["a", "b"],
            "vibe_brace.shell_commands": ["a ", "", " b"],
        },
    ),
    (
        "pipe-amp",
        "a |& b",
        {
            "shellwords.split_commands": ["a ", "", " b"],
            "shellwords.segments_of": ["a", "b"],
            "cmd_guard.unquoted_segments": ["a ", "", " b"],
            "safeshell._simple_commands": ["a", "b"],
            "prepare_checks._segments": ["a", "", "b"],
            "vibe_brace.shell_commands": ["a ", "& b"],
        },
    ),
    (
        "case arm double semicolon",
        "case x in a) b;; esac",
        {
            "shellwords.split_commands": ["case x in a) b", "", " esac"],
            "shellwords.segments_of": ["case x in a", "b", "esac"],
            "cmd_guard.unquoted_segments": ["case x in a) b", "", " esac"],
            "safeshell._simple_commands": ["case x in a) b", "esac"],
            "prepare_checks._segments": ["case x in a", "b", "", "esac"],
            "vibe_brace.shell_commands": ["case x in a) b", "", " esac"],
        },
    ),
    (
        "unbalanced quote",
        "echo 'abc; ls",
        {
            "shellwords.split_commands": ["echo 'abc", " ls"],
            "shellwords.segments_of": ["echo 'abc; ls"],
            "cmd_guard.unquoted_segments": ["echo 'abc", " ls"],
            "safeshell._simple_commands": "raise ValueError",
            "prepare_checks._segments": ["echo 'abc; ls"],
            "vibe_brace.shell_commands": ["echo 'abc; ls"],
        },
    ),
    (
        "prose apostrophe",
        "echo don't; ls",
        {
            "shellwords.split_commands": ["echo don't", " ls"],
            "shellwords.segments_of": ["echo don't; ls"],
            "cmd_guard.unquoted_segments": ["echo don't", " ls"],
            "safeshell._simple_commands": "raise ValueError",
            "prepare_checks._segments": ["echo don't; ls"],
            "vibe_brace.shell_commands": ["echo don't; ls"],
        },
    ),
    (
        "PID $$ before a single quote: the quote is plain, so the `;` cuts",
        "echo $$'a\\' ; touch pwned #'",
        {
            "shellwords.split_commands": ["echo $$'a\\' ", " touch pwned #'"],
            "shellwords.segments_of": ["echo $$'a\\'", "touch pwned #'"],
            "cmd_guard.unquoted_segments": ["echo $$'a\\' ", " touch pwned #'"],
            "safeshell._simple_commands": "raise ValueError",
            "prepare_checks._segments": ["echo $$a\\", "touch pwned #'"],
            "vibe_brace.shell_commands": ["echo $$'a\\' ", " touch pwned #'"],
        },
    ),
    (
        "`#` inside a parameter expansion is a word, so the `;` after it cuts",
        "echo ${x:- #}; ls",
        {
            "shellwords.split_commands": ["echo ${x:- #}", " ls"],
            "shellwords.segments_of": ["echo $", "x:- #", "ls"],
            "cmd_guard.unquoted_segments": ["echo ${x:- #}", " ls"],
            "safeshell._simple_commands": ["echo ${x:- #}", "ls"],
            "prepare_checks._segments": ["echo ${x:- #}", "ls"],
            "vibe_brace.shell_commands": ["echo ${x:- #}", " ls"],
        },
    ),
    (
        "backslash-newline after a comment line: the newline ends the comment, the next line is a command",
        "echo # x \\\nls; rm y",
        {
            "shellwords.split_commands": ["echo # x \\", "ls", " rm y"],
            "shellwords.segments_of": ["echo # x \\", "ls", "rm y"],
            "cmd_guard.unquoted_segments": ["echo # x \\", "ls", " rm y"],
            "safeshell._simple_commands": "raise ValueError",
            "prepare_checks._segments": ["echo # x \\", "ls", "rm y"],
            "vibe_brace.shell_commands": ["echo # x ls; rm y"],
        },
    ),
]


class SplitterTableTest(unittest.TestCase):
    def test_each_splitter_gives_its_cell_for_each_row(self):
        """Every row, through every splitter: the cell is the splitter's present result."""
        for what, cmd, cells in TABLE:
            for name, split in SPLITTERS.items():
                with self.subTest(row=what, splitter=name):
                    self.assertEqual(_cell(split, cmd), cells[name])

    def test_safeshell_cuts_where_shellwords_cuts(self):
        """Where shellwords cuts a row, safeshell gives one token list per non-empty piece: one command boundary list for both.
        Compares piece counts only, not the words; rows whose safeshell cell is `raise ...` are skipped (safeshell refuses them, so they have no cut to compare)."""
        for what, cmd, cells in TABLE:
            safe = cells["safeshell._simple_commands"]
            if not isinstance(safe, list):  # `raise ...`: safeshell refuses the row, so it has no cut to compare
                continue
            with self.subTest(row=what):
                pieces = [p for p in _cell(shellwords.split_commands, cmd) if p.strip()]
                self.assertEqual(len(safe), len(pieces))

    def test_every_row_has_a_cell_for_every_splitter(self):
        """No row leaves a splitter out, so a new splitter needs a cell in every row."""
        for what, _, cells in TABLE:
            with self.subTest(row=what):
                self.assertEqual(set(cells), set(SPLITTERS))


class ShellParserResultTest(unittest.TestCase):
    def test_doc_holds_one_result_line(self):
        """docs/modules/shell-parser.md holds exactly one RESULT line, and it reads adopt or scanner."""
        path = os.path.join(TOOLS, "..", "..", "docs", "modules", "shell-parser.md")
        with open(path, encoding="utf-8") as fh:
            results = [line.rstrip("\n") for line in fh if line.startswith("RESULT:")]
        self.assertEqual(len(results), 1)
        self.assertIn(results[0], ("RESULT: adopt", "RESULT: scanner"))
