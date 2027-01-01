"""Settings of the guard of a Mistral Vibe session that depend on the sandbox around it (pipeline/vibe_guard.py)."""

SANDBOX_ARG = "sandbox=1"  # the pre-tool hook's named argument of a session that runs inside the sandbox
SANDBOX_FIND_RUNS = ("-exec", "-execdir", "-ok", "-okdir")  # find actions that run the words behind them as a command
SANDBOX_OUTSIDE_POLICY = "ask"  # vibe's own rule for a path outside its workdir: "ask" runs the call under auto-approve, the mounts bound it
CONFINED_OUTSIDE_POLICY = "deny"  # the same without a sandbox: vibe refuses the call
