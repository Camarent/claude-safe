"""Haiku fallback: one metered headless Haiku session answers in place of the local model when the local model is down. Neutral module: search/ and pipeline/ both use it, neither imports the other's fallback."""

from pipeline import claude, metrics
from pipeline import session as session_mod
from pipeline.configuration import CONTEXT_FALLBACK_MODEL, CONTEXT_FALLBACK_TURNS
from pipeline.ctx import Ctx
from pipeline.run import Run
from pipeline.util import swallowed

CONTEXT_TAG = "context-fallback"  # session tag and metrics id of the default Haiku answer when the local model is down
CONTEXT_CHARS = 6000  # size cap of one Haiku answer's prompt


def haiku_answer(a, c, repo, prompt, tag=CONTEXT_TAG, max_chars=CONTEXT_CHARS, kind="context") -> str:
    """-> the result text of ONE headless Haiku session over PROMPT (capped at MAX_CHARS); "" when the session fails. Its usage is one metrics row of category KIND."""
    try:
        args = claude.claude_args(None, CONTEXT_FALLBACK_MODEL, None, prompt[:max_chars], run_dir=repo, max_turns=CONTEXT_FALLBACK_TURNS)
        u = session_mod.session_of(a)(args, repo)
        metrics.session_line(c, tag, kind, CONTEXT_FALLBACK_MODEL, u, task=tag)
        if u.get("error") or not (u.get("result") or "").strip():
            return ""
        return u["result"].strip()
    except Exception as ex:  # noqa: BLE001  # KEEP: the fill is optional; logged, the caller runs without it
        swallowed("haiku.haiku_answer", ex)
        return ""


def haiku_fn(a, repo, tag):
    """-> a function PROMPT -> answer text: the Haiku fallback of one call site. A is the args namespace (stage, dir, session); TAG names the session and its metrics row."""
    c = Ctx(Run(stage=a.stage, dir=repo, session=getattr(a, "session", None)))
    return lambda prompt: haiku_answer(a, c, repo, prompt, tag=tag)
