---
paths: [agent-pipeline/tools/pipeline/vibe_sign_in.py, agent-pipeline/tools/pipeline/vibe_token_writer.py, agent-pipeline/tools/pipeline/configuration/vibe_sign_in.py]
summary: the credential of a Mistral Vibe session: the API key, or a short-lived token of the browser sign-in whose refresh token stays on the host
---
# vibe-sign-in

## Purpose
A Vibe session of the pipeline works with the browser sign-in of the user and never holds the sign-in itself. The sandbox is described in [providers.md](providers.md).

## Public surface
- Which one ([vibe_sign_in.py](../../agent-pipeline/tools/pipeline/vibe_sign_in.py)): `uses_sign_in` decides as Vibe does for a headless run. The choice recorded in `~/.vibe/auth_mechanism.json` counts; without a record a stored browser sign-in comes before an API key. So a sign-in wins over a key in `.env`.
- API key: the session reads `~/.vibe/.env` through a link, as before.
- Browser sign-in: the session gets no key. `kept` puts one file in its private Vibe home, read-only inside the sandbox: the ID token, which Vibe sends to the API and which lives 15 minutes, the ids of the account and the organization, and the time it ends. The refresh token and the access token stay on the host.
- [vibe_token_writer.py](../../agent-pipeline/tools/pipeline/vibe_token_writer.py) writes that file on the host, with the Python of Vibe and Vibe's own sign-in code and locks. It renews the sign-in of the user in `~/.vibe/oidc_tokens.json` as Vibe itself does, so the user's Vibe stays signed in. Mistral gives a new refresh token each time. It uses a private module of Vibe (3.2); a version without it makes a clean failure.
- A token with less than 300 s left is renewed, before the session and by a thread while it runs; a failed try is made again every 30 s. Vibe reads the file again when its token is about to end.
- No valid token, before or during the session: a clean failure of the kind `sign_in` (`vibe sign-in: ...; run `vibe` once on this host and sign in`), and the role reruns on claude. Vibe stops by itself at its next model call, so nothing hangs.
- On a host without a sandbox no session starts beside a browser sign-in, because it could read the whole sign-in in the home folder.
- Only `wave.py` and `plan.py` pass `kept` in. Without it a run knows only the API key, so no test can renew the sign-in of the user.
- A text with the form of a token is taken out of the result, the refused calls, the report and the listed outputs of a session.
- The connectors of the Mistral account are off in a session.

## Invariants and gotchas
- LIMIT: a session can read its own ID token and use it, also against other services of the API host, until it ends. The token holds the name and the email of the user. The redaction knows the plain form only: a session that encodes the token, or commits it in the worktree, is not stopped.
- The token file is written over in place, at a fixed size, because the sandbox shows this very file. Never replace it with a new one.
- The writer must not be stopped between the exchange and the save: the old refresh token is used up then, and the user would be signed out. A stop of the driver leaves it running; only its time limit (180 s, above the limits of Vibe's own refresh) ends it.

## Depends on / used by
- Depends on: Vibe 3.2, its Python and its `OidcService`; the constants of `configuration/vibe_sign_in.py`.
- Used by: `run` (provider_vibe.py), `confine` and `read_only_files` (vibe_guard.py), the entry points `wave.py` and `plan.py`.
