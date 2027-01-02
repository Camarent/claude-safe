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
SIGN_IN_TURN = ".cache/cs-pipeline/vibe-renewal"  # below the home folder: only the writer that holds a lock on this file renews, on the whole host
SIGN_IN_TURN_WAIT_S = 240  # most seconds to wait for that lock; above SIGN_IN_WRITER_TIMEOUT_S, so no writer starts while another may still exchange
SIGN_IN_TURN_POLL_S = 0.2  # seconds between two looks at it
SIGN_IN_READ_LOCK_FORM = ".{name}.lock"  # file beside a token file that Vibe locks while it reads it; the writer holds it while it writes
SIGN_IN_READ_LOCK_WAIT_S = 5  # most seconds the writer waits for it: a session that keeps it harms only itself
ENV_SIGN_IN_HOME = "PIPELINE_VIBE_HOME"  # env of the driver: another Vibe home with a sign-in of its own for the pipeline; unset: the home of the user
SIGN_IN_FAILED_MARK = "vibe sign-in:"  # the first words of the error of a run that had no valid token
SIGN_IN_UNBOXED = "a session outside the sandbox could read the whole sign-in"  # why such a session does not start
SIGN_IN_ADVICE = "on this host run `{home}VIBE_TOKEN_STORE=file vibe --setup` and sign in"  # also right for a sign-in in the keyring
SIGN_IN_ADVICE_HOME = "VIBE_HOME={folder} "  # its {home} when ENV_SIGN_IN_HOME is set
SIGN_IN_JWT_RE = r"eyJ[\w-]{8,}(?:\.[\w-]*){0,2}"  # an ID token, or the first part of one that was cut: its second part holds the name and the email
SIGN_IN_REDACTED = "[token removed]"
