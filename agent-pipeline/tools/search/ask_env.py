#!/usr/bin/env python3
"""Install the embedding library and model of `lp find` on a host: python3 -I ask_env.py

Puts a venv and the model files under ASK_HOME (pipeline.configuration). A finished install of the same packages and model is left alone.
Exit 0: ready. Exit 1: not installed, with the reason on stderr; `lp find` then works on keywords and symbols alone.
The container image bakes both and names them with ASK_CODE_PY and ASK_MODEL_PATH; with ASK_CODE_PY set this script does nothing."""

import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir
from pipeline.configuration import (
    ASK_CACHE_DIR,
    ASK_EMBED_PACKAGES,
    ASK_HOME,
    ASK_INSTALL_TIMEOUT_S,
    ASK_MODEL_DIR,
    ASK_MODEL_REPO,
    ASK_MODEL_REVISION,
    ASK_VENV_PY,
    ENV_ASK_PY,
)

FETCH_MODEL = "import sys; from huggingface_hub import snapshot_download; snapshot_download(sys.argv[1], revision=sys.argv[2], local_dir=sys.argv[3])"
WANTED = {"packages": list(ASK_EMBED_PACKAGES), "model": f"{ASK_MODEL_REPO}@{ASK_MODEL_REVISION}"}


def runner(seconds) -> Callable[[list[str]], str]:
    """-> run(cmd): run CMD with downloads allowed -> "" when it worked, else why not.
    All calls together get SECONDS. What the libraries cache stays in ASK_CACHE_DIR."""
    end = time.monotonic() + seconds
    env = {**os.environ, "HF_HUB_OFFLINE": "0", "HF_HUB_DISABLE_PROGRESS_BARS": "1", "HF_HOME": os.path.join(ASK_CACHE_DIR, "huggingface")}

    def run(cmd) -> str:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=max(1.0, end - time.monotonic()), check=False, env=env)
        except subprocess.TimeoutExpired:
            return f"not finished after {seconds:g} s"
        except OSError as ex:
            return str(ex)
        return "" if r.returncode == 0 else (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1].strip()

    return run


def installed(stamp) -> bool:
    """True when STAMP, written after the last step of an install, names the wanted packages and model."""
    try:
        return json.loads(Path(stamp).read_text(encoding="utf-8")) == WANTED and os.path.exists(ASK_VENV_PY)
    except (OSError, ValueError):  # no stamp, or a broken one: install again
        return False


def install(uv, run: Callable[[list[str]], str]) -> str:
    """Build the venv and fetch the model, each step through RUN -> "" when ready, else what failed and why."""
    stamp = Path(ASK_HOME, "installed.json")
    if installed(stamp):
        return ""
    if not uv:
        return "uv is not on PATH (https://docs.astral.sh/uv/)"
    os.makedirs(ASK_HOME, exist_ok=True)
    stamp.unlink(missing_ok=True)
    venv = os.path.dirname(os.path.dirname(ASK_VENV_PY))
    steps = (
        ("create the venv", [uv, "venv", "-q", "--clear", venv]),
        ("install the packages (needs the network)", [uv, "pip", "install", "-q", "--python", ASK_VENV_PY, *ASK_EMBED_PACKAGES]),
        ("download the model (needs the network)", [ASK_VENV_PY, "-I", "-c", FETCH_MODEL, ASK_MODEL_REPO, ASK_MODEL_REVISION, ASK_MODEL_DIR]),
    )
    for what, cmd in steps:
        if why := run(cmd):
            return f"could not {what}: {why}"
    stamp.write_text(json.dumps(WANTED), encoding="utf-8")
    return ""


def main(uv=None, run: Callable[[list[str]], str] = lambda _cmd: "no installer given") -> int:
    if os.environ.get(ENV_ASK_PY):
        return 0
    if why := install(uv, run):
        print(f"code search: {why}. `lp find` works on keywords and symbols alone until then.", file=sys.stderr)
        return 1
    print(f"code search: embedding model ready in {ASK_HOME}")
    return 0


if __name__ == "__main__":
    sys.exit(main(shutil.which("uv"), runner(ASK_INSTALL_TIMEOUT_S)))
