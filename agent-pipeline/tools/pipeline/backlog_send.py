"""The notification sender of the backlog.md loop: reads the Telegram secrets file, posts one sendMessage per text through an injected post function, and keeps unsent texts in the outbox. It only sends; it never reads incoming bot messages."""

import http.client
import json
import logging
import urllib.parse
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from .backlog_state import LoopState
from .configuration import (
    BACKLOG_SECRET_CHAT_KEY,
    BACKLOG_SECRET_TOKEN_KEY,
    BACKLOG_SENDER_NONE,
    BACKLOG_SENDER_TELEGRAM,
    BACKLOG_TAIL_COMMAND,
    BACKLOG_TELEGRAM_API,
    BACKLOG_TELEGRAM_MAX_CHARS,
    BACKLOG_TELEGRAM_METHOD,
    BACKLOG_TELEGRAM_OK_STATUS,
    BACKLOG_TELEGRAM_TIMEOUT_S,
)
from .message_split import split_message, text_units

logger = logging.getLogger(__name__)

Post = Callable[[str, bytes], int]  # posts the body to the URL and gives the HTTP status
Sender = Callable[[str], bool]  # sends one text and gives True when it was sent
SECRET_KEYS = (BACKLOG_SECRET_TOKEN_KEY, BACKLOG_SECRET_CHAT_KEY)
VALID_SENDERS = (BACKLOG_SENDER_TELEGRAM, BACKLOG_SENDER_NONE)


QUOTE_PAIR_LEN = 2


def _unquote(value: str) -> str:
    """-> `value` without one pair of matching single or double quotes around it."""
    if len(value) >= QUOTE_PAIR_LEN and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def read_secrets(path: Path, keys: Sequence[str] = SECRET_KEYS) -> dict[str, str]:
    """-> the KEYS (default: the Telegram keys) of the KEY=value file at `path`, with or without `export` and quotes; {} when the file is missing. The text is read as data, never run by a shell."""
    if not path.exists():
        return {}
    found: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = raw.strip().removeprefix("export ").partition("=")
        key = key.strip()
        if sep and key in keys:
            found[key] = _unquote(value.strip())
    return found


def _tail_entities(text: str) -> str | None:
    """-> the JSON list of one `pre` entity over the last line of text when that line starts with the tail command and a space; None otherwise. Offset and length are in UTF-16 units."""
    start = text.rfind("\n") + 1
    line = text[start:]
    if not line.startswith(f"{BACKLOG_TAIL_COMMAND} "):
        return None
    return json.dumps([{"type": "pre", "offset": text_units(text[:start]), "length": text_units(line)}])


def telegram_sender(secrets: Mapping[str, str], post: Post, quiet: bool = False) -> Sender:
    """-> a sender that posts each text to the chat of `secrets` through `post`, a text over the Telegram limit as numbered parts (split_message). A text whose last line is the tail command also sends its `pre` entities; the text itself is unchanged. A QUIET sender delivers without a sound. A missing key, a network error or a status other than the OK status gives False and one log line with the error class or the status only."""
    missing = [key for key in SECRET_KEYS if not secrets.get(key)]

    def send(text: str) -> bool:
        if missing:
            logger.error("telegram send skipped: the secrets file lacks %s", ", ".join(missing))
            return False
        return all(send_part(part) for part in split_message(text, BACKLOG_TELEGRAM_MAX_CHARS))

    def send_part(text: str) -> bool:
        url = f"{BACKLOG_TELEGRAM_API}/bot{secrets[BACKLOG_SECRET_TOKEN_KEY]}/{BACKLOG_TELEGRAM_METHOD}"
        fields = {"chat_id": secrets[BACKLOG_SECRET_CHAT_KEY], "text": text}
        if quiet:
            fields["disable_notification"] = "true"
        if (entities := _tail_entities(text)) is not None:
            fields["entities"] = entities
        body = urllib.parse.urlencode(fields)
        try:
            status = post(url, body.encode("utf-8"))
        except (OSError, http.client.HTTPException) as err:
            logger.error("telegram send failed: %s", type(err).__name__)
            return False
        if status != BACKLOG_TELEGRAM_OK_STATUS:
            logger.error("telegram send failed: HTTP status %s", status)
            return False
        return True

    return send


def _log_sender(text: str) -> bool:
    """The sender of the `none` setting: logs the text and sends nothing."""
    logger.info("notification: %s", text)
    return True


def make_sender(sender: str, secrets_path: Path, post: Post, quiet: bool = False) -> Sender:
    """-> the sender that the `sender` setting names; QUIET: it delivers without a sound. Any other name raises ValueError listing the valid names."""
    if sender == BACKLOG_SENDER_TELEGRAM:
        return telegram_sender(read_secrets(secrets_path), post, quiet)
    if sender == BACKLOG_SENDER_NONE:
        return _log_sender
    raise ValueError(f"unknown notification sender {sender!r}; valid senders: {', '.join(VALID_SENDERS)}")


def deliver(text: str, send: Sender, loop_state: LoopState) -> bool:
    """Send the outbox texts, oldest first, then `text`. -> True when every text was sent."""
    return flush(send, loop_state, text)


def flush(send: Sender, loop_state: LoopState, *texts: str) -> bool:
    """Send the outbox texts, oldest first, then `texts`. A text over the Telegram limit goes as numbered parts (split_message). The first part that fails stays in the outbox with the parts after it, so a sent part is not sent again. -> True when every text was sent."""
    queued = [part for text in [*loop_state.read_outbox(), *texts] for part in split_message(text, BACKLOG_TELEGRAM_MAX_CHARS)]
    if not queued:
        return True
    for index, pending in enumerate(queued):
        if not send(pending):
            loop_state.save_outbox(queued[index:])
            return False
    loop_state.clear_outbox()
    return True


def http_post(url: str, body: bytes) -> int:
    """POST `body` to the https `url` and -> the HTTP status. A non-2xx answer is returned, not raised; a network error propagates as OSError or http.client.HTTPException. The composition root passes this as the post function."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError(f"post URL must be https with a host; got scheme {parts.scheme!r}")
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    connection = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=BACKLOG_TELEGRAM_TIMEOUT_S)
    try:
        connection.request("POST", target, body=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
        return connection.getresponse().status
    finally:
        connection.close()
