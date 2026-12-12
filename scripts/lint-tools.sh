#!/usr/bin/env bash
# shlint: shellcheck over the runner scripts and hadolint over the Dockerfile.
# CI runs the runner image's preinstalled shellcheck (ci.yml, no install step); here shellcheck is fetched at SHELLCHECK_VERSION.
# hadolint is pinned to the same release and sha256 as ci.yml.
# Each tool is fetched once into DEV_UV_DIR/tools under a versioned name when absent; its sha256 is checked before unpack or run.
# A failed download or checksum exits 2. Run by `scripts/dev.sh shlint`, which `scripts/dev.sh check` calls.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

uvdir="${DEV_UV_DIR:-$root/.uv}"
tools="$uvdir/tools"

SHELLCHECK_VERSION=v0.11.0   # GPL-3.0; dev tool only, not shipped
SHELLCHECK_SHA256=b7af85e41cc99489dcc21d66c6d5f3685138f06d34651e6d34b42ec6d54fe6f6
SHELLCHECK_URL="https://github.com/koalaman/shellcheck/releases/download/$SHELLCHECK_VERSION/shellcheck-$SHELLCHECK_VERSION.linux.x86_64.tar.gz"
HADOLINT_VERSION=v2.12.0   # GPL-3.0; dev tool only, not shipped; the CI workflow pins the same release and sha256
HADOLINT_SHA256=56de6d5e5ec427e17b74fa48d51271c7fc0d61244bf5c90e828aab8362d55010
HADOLINT_URL="https://github.com/hadolint/hadolint/releases/download/$HADOLINT_VERSION/hadolint-Linux-x86_64"

# fetch_checked URL SHA256 DEST: download to DEST.part, verify the sha256, then move it into place; exit 2 on any failure
fetch_checked() {
  local url="$1" sha="$2" dest="$3" part="$3.part"
  if ! curl -fsSL -o "$part" "$url"; then
    rm -f "$part"
    echo "shlint: download failed: $url" >&2
    exit 2
  fi
  if ! printf '%s  %s\n' "$sha" "$part" | sha256sum -c --quiet -; then
    rm -f "$part"
    echo "shlint: sha256 mismatch for $url (expected $sha)" >&2
    exit 2
  fi
  mv "$part" "$dest"
}

# the versioned names: a pin bump finds no file under the new name and fetches again
SHELLCHECK_BIN="$tools/shellcheck-$SHELLCHECK_VERSION/shellcheck"
HADOLINT_BIN="$tools/hadolint-$HADOLINT_VERSION"

ensure_shellcheck() {
  local bin="$SHELLCHECK_BIN" archive="$tools/shellcheck-$SHELLCHECK_VERSION.tar.gz"
  if [ -x "$bin" ]; then return 0; fi
  mkdir -p "$tools"
  fetch_checked "$SHELLCHECK_URL" "$SHELLCHECK_SHA256" "$archive"
  if ! tar -xzf "$archive" -C "$tools" "shellcheck-$SHELLCHECK_VERSION/shellcheck"; then
    rm -f "$archive"
    echo "shlint: unpack failed: $archive" >&2
    exit 2
  fi
  rm -f "$archive"
  chmod 0755 "$bin"
}

ensure_hadolint() {
  local bin="$HADOLINT_BIN"
  if [ -x "$bin" ]; then return 0; fi
  mkdir -p "$tools"
  fetch_checked "$HADOLINT_URL" "$HADOLINT_SHA256" "$bin"
  chmod 0755 "$bin"
}

ensure_shellcheck
ensure_hadolint
"$SHELLCHECK_BIN" --severity=warning run.sh entrypoint.sh scripts/*.sh
"$HADOLINT_BIN" --failure-threshold error Dockerfile
