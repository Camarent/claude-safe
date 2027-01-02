"""Commands that start another command: the guards read the command behind them (qrun_chain.strip_prefix, command_wrap, vibe_git)."""

PREFIX_WORDS = ("env", "command", "exec", "builtin", "nohup", "timeout", "nice", "ionice", "stdbuf", "setsid", "time")  # the next word is the command
WRAPPER_WORDS = (*PREFIX_WORDS, "xargs", "sudo")  # with those that a guard may refuse for themselves
WRAPPER_POSITIONAL = {"timeout": 1}  # wrapper words that take N positional words before the command (timeout DURATION)
WRAPPER_VALUE_OPTS = {  # per wrapper: the options that take the next token as their value
    "env": ("-u", "--unset", "-C", "--chdir"),
    "exec": ("-a",),
    "timeout": ("-s", "--signal", "-k", "--kill-after"),
    "nice": ("-n", "--adjustment"),
    "ionice": ("-c", "-n", "-p", "-P", "-u"),
    "stdbuf": ("-i", "-o", "-e"),
    "xargs": ("-a", "-d", "-E", "-I", "-L", "-n", "-P", "-s"),
    "sudo": ("-u", "-g", "-C", "-h", "-p", "-r", "-U"),
    "time": ("-f", "-o"),
}
ENV_FOLDER_OPTS = ("-C", "--chdir")  # `env -C DIR cmd`: cmd runs in DIR
ENV_SPLIT_OPTS = ("-S", "--split-string")  # `env -S 'cmd args'`: the value is a command line of its own
ENV_SPLIT_PREFIXES = ("-S", "--split-string=")  # the same option with the value attached

SHELL_WORDS = ("bash", "sh", "zsh", "dash", "ksh")  # shells whose `-c` string is a command line of its own
SHELL_VALUE_OPTS = ("-o", "+o", "-O", "+O", "--rcfile", "--init-file")  # shell options that take the next word
EVAL_WORD = "eval"  # the shell builtin whose words form a command line of their own

QRUN_VALUE_OPTS = ("--cwd", "--log", "--max-lines")  # options of qrun.py, all with a value; argparse takes a shorter spelling too
SNIP_RUN_WORDS = ("run", "proxy")  # `snip run [--] cmd`; `snip cmd` runs cmd too
SNIP_TEXT_WORDS = ("check",)  # snip subcommands that only read the command behind them
UV_WORD, UV_RUN_WORD = "uv", "run"  # `uv run [options] cmd`
UV_VALUE_OPTS = (  # options of `uv run` that take the next word
    "--with",
    "--with-editable",
    "--with-requirements",
    "--extra",
    "--group",
    "--only-group",
    "--no-group",
    "--env-file",
    "--package",
    "--python",
    "-p",
    "--project",
    "--directory",
    "--index",
    "--index-url",
    "-i",
    "--cache-dir",
)

# shell word -> the word that ends its structure
CONTROL_CLOSERS = {"if": "fi", "for": "done", "while": "done", "until": "done", "select": "done", "case": "esac"}
CONTROL_INNER = ("then", "do", "else", "elif", "!", "coproc")  # shell words a command follows
