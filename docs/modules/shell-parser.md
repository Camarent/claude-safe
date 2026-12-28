# Shell parser

The shell splitters cut a command string into pieces. Six splitters exist today. Their former six-splitter table test is gone; `split_commands` and `segments_of` keep its rows in `test_shellwords.py`.

## Tree-sitter trial

Question: can `tree-sitter` with its bash grammar be the one parser for the splitters? Isolated-mode hooks run `python3 -I`, and the runtime has no dependency today, so the install must be proven on host and in the container image.

Commands tried, in order:

1. `pip download tree-sitter tree-sitter-bash --no-deps -d <scratch>/whl`: fetched `tree_sitter-0.27.0` (cp314 manylinux wheel) and `tree_sitter_bash-0.25.1` (abi3 manylinux wheel). Result: pass. Nothing installed; the wheels sit in the job scratch directory.
2. `python3 -I -c "import tree_sitter"` on the host interpreter (`/usr/bin/python3`, 3.14.4, isolated flag 1): `ModuleNotFoundError: No module named 'tree_sitter'`. Result: not installed by default.
3. Unpacked both wheels into `<scratch>/site`, then `python3 -I -` with `<scratch>/site` inserted on `sys.path`: `tree_sitter` and `tree_sitter_bash` import. Result: importable on host only with that path added; isolated mode still ignores the environment, so a plain install is still needed for the runtime.
4. Container image: the image is built from the root `Dockerfile` (`node:lts-trixie-slim` base, apt `python3`). `docker images` lists no image built from this tree, and no build ran in this task. Result: not verifiable: no container image built from `Dockerfile` with the wheels installed.
5. Table trial: each row command of `TABLE` parsed with `tree_sitter_bash`; pieces are the `command` nodes outside any other command; the result is compared with the present `shellwords.split_commands` cell.

| Row | Command | tree-sitter cut | cut at trial time | same |
| --- | --- | --- | --- | --- |
| quoted pipe | `grep "a\|b" f` | `['grep "a\|b" f']` | `['grep "a', 'b" f']` | no |
| single-quoted semicolon | `echo 'a;b' f` | `["echo 'a;b' f"]` | `["echo 'a", "b' f"]` | no |
| double-quoted semicolon | `echo "a;b" f` | `['echo "a;b" f']` | `['echo "a', 'b" f']` | no |
| single-quoted and-and | `echo 'a && b' f` | `["echo 'a && b' f"]` | `["echo 'a ", " b' f"]` | no |
| double-quoted and-and | `echo "a && b" f` | `['echo "a && b" f']` | `['echo "a ', ' b" f"]` | no |
| escaped quote then semicolon | `echo a\"b; ls` | `['echo a\"b', 'ls']` | `['echo a\"b', ' ls']` | no |
| comment holding semicolon | `ls # a; b` | `['ls']` | `['ls # a', ' b']` | no |
| descriptor redirect 2>&1 | `make 2>&1` | `['make']` | `['make 2>&1']` | no |
| bash &> redirect | `make &>o` | `['make']` | `['make &>o']` | no |
| newline | `ls` + newline + `rm x` | `['ls', 'rm x']` | `['ls', 'rm x']` | yes |
| command substitution in double quotes | `echo "$(a; b)"` | `['echo "$(a; b)"']` | `['echo "$(a', ' b)"']` | no |
| backtick body | echo + backtick `a; b` + backtick | `['echo `a; b`']` | `['echo `a', ' b`']` | no |
| heredoc | `cat <<EOF` + `x; y` + `EOF` + `ls` | `['cat', 'ls']` | `['cat <<EOF', 'x', ' y', 'EOF', 'ls']` | no |
| or-or | `a \|\| b` | `['a', 'b']` | `['a ', ' b']` | no |
| pipe-amp | `a \|& b` | `['a', 'b']` | `['a ', '', ' b']` | no |
| case arm double semicolon | `case x in a) b;; esac` | `['b']` | `['case x in a) b', '', ' esac']` | no |
| unbalanced quote | `echo 'abc; ls` | error node: raises `ValueError` | `["echo 'abc", ' ls']` | no |
| prose apostrophe | `echo don't; ls` | error node: raises `ValueError` | `["echo don't", ' ls']` | no |

The tree-sitter cut drops redirect and heredoc text because it keeps only `command` nodes; a real splitter needs `redirected_statement` handling before the comparison means anything.

6. Guard tests with the tree-sitter cut swapped in for `shellwords.split_commands` (error node raises `ValueError`): seven modules, `test_shellwords`, the table test since deleted, `test_safeshell`, `test_safeshell_characterization`, `test_vibe_shell_keywords`, `test_brief_shell_rules`, `test_plan_shell_syntax`. Result: 29 tests run, 18 failures, 1 error. The 17 failures are the `split_commands` cells of the table rows except `newline`; the 18th is `test_each_caller_rule`. The error is `test_matches_old_regex` (`StartsCommandTest`, `test_shellwords`): `ValueError` raised from `starts_command`, which the tree-sitter cut makes raise on an error node.

Result: the guard tests fail with the swap and the container install is not proven. Neither the guard tests nor the install passed, so the verdict is scanner.

## One parser

`pipeline.shellwords` is the one parser that cuts a command line at separators. `split_commands` cuts at `&&`, `||`, `;`, pipes, a background `&` and newlines, each only outside quotes, comments and escapes. `safeshell._simple_commands` and `review_guard.chain_verdict` take their cuts from it.

Word tokenizers stay after the cut: they read the words of one piece and find no boundary. They are `seg_words` in `review_guard` (shlex, quotes kept) and `safeshell._piece_tokens` (shlex, redirects kept as tokens).

If `pipeline.shellwords` fails to import, `review_guard` denies every call and `safeshell.check` refuses every command, with the import error in the reason.

RESULT: scanner
