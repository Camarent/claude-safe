---
paths: [agent-pipeline/tools/pipeline/vibe_sign_in.py, agent-pipeline/tools/pipeline/vibe_token_writer.py, agent-pipeline/tools/pipeline/configuration/vibe_sign_in.py, agent-pipeline/tools/pipeline/gate_hide.py]
summary: the credential of a Mistral Vibe session: the API key, or a short-lived token of the browser sign-in whose refresh token stays on the host
---
# vibe-sign-in

## Purpose
A Vibe session of the pipeline works with the browser sign-in of the user and never holds the sign-in itself. The sandbox is described in [providers.md](providers.md).

## Public surface
- Which one ([vibe_sign_in.py](../../agent-pipeline/tools/pipeline/vibe_sign_in.py)): `uses_sign_in` decides as Vibe does for a headless run. The choice recorded in `~/.vibe/auth_mechanism.json` counts; without a record a stored browser sign-in comes before an API key. So a sign-in wins over a key in `.env`.
- API key: the session reads `~/.vibe/.env` through a link, as before.
- Browser sign-in: the session gets no key. `kept` puts one file in its private Vibe home, read-only inside the sandbox: the ID token, which Vibe sends to the API and which lives 15 minutes, the ids of the account and the organization, and the time it ends. The refresh token and the access token stay on the host.
- [vibe_token_writer.py](../../agent-pipeline/tools/pipeline/vibe_token_writer.py) writes that file on the host, with the Python of Vibe and Vibe's own sign-in code and locks. It renews the sign-in of the user in `~/.vibe/oidc_tokens.json` as Vibe itself does, so the user's Vibe stays signed in. Mistral gives a new refresh token each time. One call at a time runs on the host, under a lock the writer itself holds, so two drivers never renew at once. It uses a private module of Vibe (3.2); a version without it makes a clean failure.
- A token with less than 300 s left is renewed, before the session and by a thread while it runs; a failed try is made again every 30 s. Without a live session nothing is renewed. Vibe reads the file again when its token is about to end.
- No valid token, before or during the session: a clean failure of the kind `sign_in` (`vibe sign-in: ...`, with the command that signs in to the file), and the role reruns on claude. Vibe stops by itself at its next model call, so nothing hangs.
- The pipeline reads the token file only. A sign-in that Vibe kept in the keyring of the system, or as its fallback entry, is the same failure; the remedy is `VIBE_TOKEN_STORE=file vibe --setup`.
- On a host without a sandbox no session starts beside a browser sign-in, whoever calls, because it could read the whole sign-in in the home folder. `vibe_bakeoff.py`, which has no sandbox, refuses too.
- Only `wave.py` and `plan.py` pass `kept` in. Without it a run knows only the API key, so no test can renew the sign-in of the user.
- A text with the form of a token, whole or cut, is taken out of the result, the error, the refused calls, and each report, plan file and listed output of a session before it leaves the sandbox.
- The connectors of the Mistral account are off in a session, with an API key too. This is no boundary: the session can call that API itself with its token.

### A sign-in of its own for the pipeline (optional)
A renewal that is lost half way signs out the store it belongs to. To keep that away from your own Vibe, give the pipeline a second sign-in:
1. Run `VIBE_HOME=<folder> VIBE_TOKEN_STORE=file vibe --setup` and sign in by browser. Choose a folder outside every project and outside `/tmp`.
2. Set `PIPELINE_VIBE_HOME=<folder>` in the environment of the driver. Without it the pipeline uses `~/.vibe`.

With it set, a folder without a valid sign-in is a clean failure; the pipeline does not go back to the API key or to your own sign-in.

### Test lines and gate commands
They run code a session wrote, on the host. [gate_hide.py](../../agent-pipeline/tools/pipeline/gate_hide.py) starts them with the folders of `GATE_HIDDEN_DIRS` (`~/.vibe`) and the one of `PIPELINE_VIBE_HOME` empty, whenever such a folder holds something. The other files, the network and the environment stay. Known forms of credentials are taken out of their output, so none goes into a later brief; URLs stay.
- Inside, no program gets more rights (`sudo`) and no second sandbox starts: the AppArmor profile Ubuntu gives `bwrap` refuses a new user namespace to everything started in it, whatever options `bwrap` gets. Chrome then stops with exit code 134.
- So nothing is hidden for a project with browser tests (`ui.own_browser_tests`, `ui.serve` or `ui.flows` in the `pipeline.json` of the project, not of the job worktree) and for the repo of the pipeline, whose tests start sandboxes. A project that starts a browser in its checks has to have one of these facts, else the browser fails.
- In those projects, and on a host where `bwrap` does not work, a test a session wrote can read the refresh token in every sign-in folder. The reports of the test run, the task gates, the merge and the final check say so in one line. What limits the harm is a sign-in only for the pipeline (above): its sessions then depend on that one alone, and you can end it without touching yours. It hides nothing: a sign-in of your own in `~/.vibe` stays readable as long as it is there, so sign in there only where you accept that.
- A job a sandboxed session worked in needs a secret scan: each commit of it is scanned, and without `gitleaks`, or when the scan fails, the task is BLOCKED, also one without a Test line.

## Invariants and gotchas
- LIMIT: a session can read its own ID token and use it, also against other services of the API host, until it ends. As the session sees it, a token is valid all the time it runs, and the last one up to 15 minutes longer. The token holds the name and the email of the user. The redaction knows the plain form only: a session that encodes the token is not stopped, and a plain one in a commit is left to the secret scan.
- LIMIT of the hidden folders: they hide files. Code in a Test line can still ask a service outside (the service manager of the user, Docker) to read one, and can read the short-lived token of a session that runs beside it in the temp folder. The other steps that run project code are not covered: acceptance, the PR gate, worktree setup (of a job worktree, and of the throwaway checkout of `red_origin.py`, which hides the folders only for the red command), publish commands. Running all of them in the sandbox of a session, or under a user of their own, would close this.
- LIMIT of the strict scan: a job without a worktree of its own has no mark of the session that worked in it. A gitleaks config file or an allow comment that the session wrote can weaken the scan.
- Not tested against the real issuer: what it does when a used refresh token comes again, and whether an ID token can create an API key that lives longer.
- Vibe exchanges the refresh token, checks the answer over the network, then saves. Saving first would need a patch of Vibe, so a writer that dies in between still costs the sign-in.
- The token file is written over in place, at a fixed size, because the sandbox shows this very file. Never replace it with a new one. The write holds the lock file Vibe takes when it reads (`.oidc_tokens.json.lock` beside it), so no reader sees half of two tokens.
- The writer must not be stopped between the exchange and the save: the old refresh token is used up then, and the user would be signed out. A stop of the driver leaves it running; only its time limit (180 s, above the limits of Vibe's own refresh) ends it.

## Depends on / used by
- Depends on: Vibe 3.2, its Python and its `OidcService`; the constants of `configuration/vibe_sign_in.py`.
- Used by: `run` (provider_vibe.py), `confine` and `read_only_files` (vibe_guard.py), `agent_sandbox.py` (what comes out of the sandbox), `testrun.py`, `final_check.py`, `merge_wave.py` and `red_origin.py` (`gate_hide`), the entry points `wave.py` and `plan.py`.
