#!/usr/bin/env bash
# Run the pipeline test suite inside the container image (read-only mount of the current folder).
#   scripts/image_test.sh [IMAGE]                  IMAGE defaults to $GATE_IMAGE, then claude-safe:rust
#   scripts/image_test.sh --firewall-case [IMAGE]  check the --firewall proxy filter with two stub hosts
set -euo pipefail

# firewall_case IMAGE: one stub host is on the allowlist and must answer through the proxy (200);
# the other is not and must be refused by the proxy (403). Exits non-zero on a wrong answer.
firewall_case() {
    local image="$1"
    local allow_file checker status=0
    allow_file="$(mktemp)"
    chmod 0644 "$allow_file"
    echo "allowed.test" > "$allow_file"
    checker="$(cat <<'PY'
import sys
import time
import urllib.error
import urllib.request

PROXY = "http://127.0.0.1:8888"
PORT = 8000
CHECKS = [("allowed.test", 200), ("refused.test", 403)]
opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": PROXY}))


def fetch(host):
    try:
        with opener.open(f"http://{host}:{PORT}/", timeout=5) as resp:
            return resp.status, ""
    except urllib.error.HTTPError as err:
        return err.code, ""
    except OSError as err:
        return None, str(err)


failed = False
for host, want in CHECKS:
    got, err = fetch(host)
    ok = got == want
    failed = failed or not ok
    print(f"{host} {'PASS' if ok else 'FAIL'} want={want} got={got} {err}".rstrip())
sys.exit(1 if failed else 0)
PY
)"
    docker run --rm --network none --cap-add NET_ADMIN -e CLAUDE_SAFE_FIREWALL=1 \
        -e CHECK_SRC="$checker" \
        --add-host allowed.test:127.0.0.1 --add-host refused.test:127.0.0.1 \
        -v "$allow_file:/etc/claude-safe/firewall-allow.txt:ro" \
        -e 'RUN_CMD=python3 -m http.server 8000 --bind 0.0.0.0 >/dev/null 2>&1 & sleep 1; python3 -I -c "$CHECK_SRC"' \
        "$image" || status=$?
    rm -f "$allow_file"
    return "$status"
}

if [[ "${1:-}" == "--firewall-case" ]]; then
    shift
    firewall_case "${1:-${GATE_IMAGE:-claude-safe:rust}}"
    exit
fi

image="${1:-${GATE_IMAGE:-claude-safe:rust}}"
exec docker run --rm --network none -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0=/src -v "$PWD":/src:ro -w /src --entrypoint python3 "$image" -I /src/agent-pipeline/tools/ptest.py
