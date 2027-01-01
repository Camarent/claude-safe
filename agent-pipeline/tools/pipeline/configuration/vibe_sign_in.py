"""Settings of the browser sign-in of Mistral Vibe (pipeline/vibe_sign_in.py, pipeline/vibe_token_writer.py). Names and formats are those of Vibe 3.2."""

SIGN_IN_TOKENS = "oidc_tokens.json"  # file in a Vibe home: the tokens of the sign-in
SIGN_IN_CHOICE = "auth_mechanism.json"  # file in a Vibe home: whether Vibe uses the sign-in or an API key
SIGN_IN_MECHANISM = "oidc"  # the value of its `mechanism` that means the sign-in
SIGN_IN_MECHANISM_RECORD = {"version": 1, "mechanism": SIGN_IN_MECHANISM, "source": "explicit"}  # what the home of a session gets
SIGN_IN_ENTRY = "cli-oidc:v1:tokens"  # the entry of the token file Vibe reads with SIGN_IN_ENV
SIGN_IN_ENV = {"VIBE_TOKEN_STORE": "file"}  # Vibe reads its tokens from the file and asks no keyring  # nosec B105  # KEEP: the name of a store, no password
SIGN_IN_FILE_BYTES = 8192  # size of the token file of a session, filled up with spaces: a new token is written over the old one in one call
SIGN_IN_MIN_LIFE_S = 300  # a token with less life left is renewed, before a session and while it runs; Mistral gives an ID token 900 s
SIGN_IN_RETRY_S = 30  # seconds between two tries to renew
SIGN_IN_WRITER = "vibe_token_writer.py"  # the program that renews and writes the token, run with the Python of Vibe
SIGN_IN_WRITER_TIMEOUT_S = 180  # above every time limit of Vibe's own refresh: a kill between the exchange and the save would sign the user out
SIGN_IN_JOIN_S = 5  # most seconds the end of a session waits for a renewal that runs
SIGN_IN_FAILED_MARK = "vibe sign-in:"  # the first words of the error of a run that had no valid token
SIGN_IN_UNBOXED = "a session outside the sandbox could read the whole sign-in"  # why such a session does not start
SIGN_IN_ADVICE = "run `vibe` once on this host and sign in"
SIGN_IN_JWT_RE = r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}"  # the form of an ID token; none leaves a session in its result or report
SIGN_IN_REDACTED = "[token removed]"
