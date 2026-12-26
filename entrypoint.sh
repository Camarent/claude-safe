#!/usr/bin/env bash
set -uo pipefail

# Egress firewall (run.sh --firewall sets CLAUDE_SAFE_FIREWALL=1). tinyproxy filters the allowlisted
# hosts; iptables lets out only the proxy's uid, loopback and DNS. The session reaches the net via the proxy.
FIREWALL_PROXY_PORT=8888
FIREWALL_PROXY_USER=tinyproxy
FIREWALL_TINYPROXY_CONF=/etc/tinyproxy/tinyproxy.conf
FIREWALL_FILTER=/etc/tinyproxy/filter
FIREWALL_ALLOWLIST=/etc/claude-safe/firewall-allow.txt
FIREWALL_RESOLV_CONF="${CLAUDE_SAFE_RESOLV_CONF:-/etc/resolv.conf}"

# firewall_resolver: first nameserver of the resolv file; empty when there is none.
firewall_resolver() {
    awk '$1 == "nameserver" { print $2; exit }' "$FIREWALL_RESOLV_CONF" 2>/dev/null
}

# firewall_tinyproxy_conf: tinyproxy config; FilterDefaultDeny refuses every host the filter does not list.
firewall_tinyproxy_conf() {
    cat <<EOF
User $FIREWALL_PROXY_USER
Group $FIREWALL_PROXY_USER
Listen 127.0.0.1
Port $FIREWALL_PROXY_PORT
ConnectPort 443
Timeout 600
Filter "$FIREWALL_FILTER"
FilterExtended Yes
FilterDefaultDeny Yes
EOF
}

# firewall_filter_lines ALLOWLIST: one anchored regex per host; a "*." host matches its subdomains only.
firewall_filter_lines() {
    awk '
        { sub(/#.*/, ""); gsub(/^[ \t\r]+|[ \t\r]+$/, "") }
        $0 == "" { next }
        {
            host = $0; prefix = ""
            if (substr(host, 1, 2) == "*.") { prefix = "([a-z0-9-]+\\.)+"; host = substr(host, 3) }
            gsub(/\./, "\\.", host)
            print "^" prefix host "$"
        }
    ' "$1"
}

# firewall_rule_lines RESOLVER: iptables OUTPUT rules, one argument list per line; the DROP comes last.
firewall_rule_lines() {
    local resolver="$1"
    echo "-A OUTPUT -o lo -j ACCEPT"
    echo "-A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT"
    echo "-A OUTPUT -p udp -d $resolver --dport 53 -j ACCEPT"
    echo "-A OUTPUT -p tcp -d $resolver --dport 53 -j ACCEPT"
    echo "-A OUTPUT -m owner --uid-owner $FIREWALL_PROXY_USER -j ACCEPT"
    echo "-A OUTPUT -j DROP"
}

# firewall_print ALLOWLIST: the tinyproxy config, the filter and the iptables commands (no changes made).
firewall_print() {
    local allowlist="$1" resolver rule
    resolver="$(firewall_resolver)"
    [[ -n "$resolver" ]] || { echo "firewall: no nameserver in $FIREWALL_RESOLV_CONF" >&2; return 1; }
    echo "# tinyproxy.conf"
    firewall_tinyproxy_conf
    echo "# filter"
    firewall_filter_lines "$allowlist" || return 1
    echo "# iptables"
    while IFS= read -r rule; do
        echo "iptables $rule"
    done < <(firewall_rule_lines "$resolver")
}

# firewall_fail MESSAGE: the session must not start with egress open.
firewall_fail() {
    echo "firewall: $1; session not started" >&2
    exit 1
}

# firewall_start: root only. Writes the filter, starts tinyproxy as its own user, applies the rules.
firewall_start() {
    local resolver rule
    local -a ruleArgs
    resolver="$(firewall_resolver)"
    [[ -n "$resolver" ]] || firewall_fail "no nameserver in $FIREWALL_RESOLV_CONF, DNS cannot be allowed"
    mkdir -p "$(dirname "$FIREWALL_TINYPROXY_CONF")" || firewall_fail "cannot create $(dirname "$FIREWALL_TINYPROXY_CONF")"
    firewall_tinyproxy_conf > "$FIREWALL_TINYPROXY_CONF" || firewall_fail "cannot write $FIREWALL_TINYPROXY_CONF"
    firewall_filter_lines "$FIREWALL_ALLOWLIST" > "$FIREWALL_FILTER" || firewall_fail "cannot write $FIREWALL_FILTER from $FIREWALL_ALLOWLIST"
    tinyproxy -c "$FIREWALL_TINYPROXY_CONF" || firewall_fail "tinyproxy did not start with $FIREWALL_TINYPROXY_CONF"
    while IFS= read -r rule; do
        read -r -a ruleArgs <<< "$rule"
        iptables "${ruleArgs[@]}" || firewall_fail "iptables failed on: $rule"
    done < <(firewall_rule_lines "$resolver")
}

# Print mode: CLAUDE_SAFE_FIREWALL_PRINT=1 entrypoint.sh ALLOWLIST prints the firewall plan; needs no root.
if [[ "${CLAUDE_SAFE_FIREWALL_PRINT:-0}" == "1" ]]; then
    firewall_print "${1:-}"
    exit $?
fi

# Root phase: only what needs root (claude update, X socket dir, ownership). Then re-exec as the
# non-root `node` user, remapped to the host uid/gid so files in the mounts are never root-owned.
# The session's HOME stays /root (every tool and rule refers to /root/.claude); it is owned by node, not by root.
if [[ "$(id -u)" == "0" ]]; then
    # Root tools (npm install, claude --version, xtools.py, firewall_start) run under a fresh HOME. The xtools
    # script, its table and the PATH folder /root/.claude/bin are read-only mounts from the checkout (run.sh
    # installItems), so the session cannot change them through its home; a session that mounts the checkout
    # itself as workspace can (README Safety).
    rootHome="$(mktemp -d)" || { echo "cannot create a root HOME with mktemp -d" >&2; exit 1; }
    export HOME="$rootHome"
    # Every exit before the exec below (firewall_fail included) removes the root HOME; exec skips EXIT traps, so the rm stays too.
    trap 'rm -rf -- "$rootHome"' EXIT
    hostUid="${HOST_UID:-1000}"; hostGid="${HOST_GID:-1000}"
    echo -e "\033[36mChecking for Claude Code updates...\033[0m"
    if npm install -g @anthropic-ai/claude-code@latest --silent >/tmp/claude-update.log 2>&1; then
        echo -e "\033[32mClaude Code is up to date ($(claude --version 2>/dev/null || echo unknown)).\033[0m"
    else
        echo -e "\033[33mCould not check for updates (offline?) — using existing version.\033[0m"
    fi
    groupmod -o -g "$hostGid" node 2>/dev/null
    usermod -o -u "$hostUid" -g "$hostGid" -d /root node 2>/dev/null
    # Vetted apt rows (EXTRA-TOOLS.md, ACCEPT, pinned) are installed here, the only place with root.
    # A row accepted mid-session is installed at the next container start.
    [[ -r /root/.claude/tools/xtools.py ]] && python3 -I /root/.claude/tools/xtools.py check --install --kinds apt >/tmp/xtools-apt.log 2>&1
    install -d -m 1777 /tmp/.X11-unix
    mkdir -p /opt/jstools /data
    # Hand over what an earlier root session left behind (host files become the host user's again).
    # Only root-owned entries are touched; -xdev keeps this to one filesystem per mount.
    for d in /root /root/.claude /root/.cache/chrome-devtools-mcp/chrome-profile /data /opt/jstools /opt/cargo /opt/rustup /workspace; do
        [[ -d "$d" ]] && find "$d" -xdev -user root -exec chown -h "$hostUid:$hostGid" {} + 2>/dev/null
    done
    [[ -f /root/.claude.json ]] && chown "$hostUid:$hostGid" /root/.claude.json
    privArgs=(--reuid=node --regid=node --init-groups)
    sessionEnv=(HOME=/root USER=node)
    if [[ "${CLAUDE_SAFE_FIREWALL:-0}" == "1" ]]; then
        firewall_start
        # The session drops net admin and raw sockets, so it cannot reprogram the rules it runs under.
        privArgs+=("--bounding-set=-net_admin,-net_raw")
        proxyUrl="http://127.0.0.1:$FIREWALL_PROXY_PORT"
        sessionEnv+=("HTTPS_PROXY=$proxyUrl" "HTTP_PROXY=$proxyUrl" "NO_PROXY=localhost,127.0.0.1,::1")
    fi
    # Root tools are done: remove the root HOME this phase made (that folder only, never an inherited HOME).
    rm -rf -- "$rootHome"
    exec setpriv "${privArgs[@]}" env "${sessionEnv[@]}" "$0" "$@"
fi

# Per-PC settings overlay (mounted by run.sh only when the host has one): its autoMode.allow entries go into the
# container settings. Written in place by the shared tool, so the settings file keeps its owner.
if [[ -f /etc/claude-safe/settings-overlay && -r /root/.claude/tools/local_settings.py && -f /root/.claude/settings.json ]]; then
    python3 -I /root/.claude/tools/local_settings.py --overlay /etc/claude-safe/settings-overlay --settings /root/.claude/settings.json || exit 1
fi

# Command index check: every hook command in settings.json and every cs-* name in paths.json must resolve on PATH.
# Warns loudly; the exit code is non-zero only when CS_STRICT=1.
if [[ -r /root/.claude/tools/cmdindex.py && -r /root/.claude/settings.json ]]; then
    python3 -I /root/.claude/tools/cmdindex.py check-path --settings /root/.claude/settings.json || exit 1
fi

# Virtual display for the browser. Chrome runs headful against this rather than
# --headless, which is trivially fingerprinted by bot detection.
export DISPLAY=:99
Xvfb "$DISPLAY" -screen 0 1920x1080x24 -nolisten tcp >/tmp/xvfb.log 2>&1 &

for _ in $(seq 1 50); do
    [[ -e "/tmp/.X11-unix/X${DISPLAY#:}" ]] && break
    sleep 0.1
done

if [[ -e "/tmp/.X11-unix/X${DISPLAY#:}" ]]; then
    echo -e "\033[32mVirtual display ready on $DISPLAY — browser tools available.\033[0m"
else
    echo -e "\033[33mXvfb did not start (see /tmp/xvfb.log) — browser tools may fail.\033[0m"
fi

chromeProfile=/root/.cache/chrome-devtools-mcp/chrome-profile
mkdir -p "$chromeProfile"

# The profile outlives the container, and so do Chrome's singleton locks if a
# session ends uncleanly. They point at the old container's hostname, so Chrome
# then refuses to start ("browser is already running") for every later session.
# Only one container uses this profile at a time, so clearing them is safe.
rm -f "$chromeProfile"/Singleton{Lock,Socket,Cookie}

# snip installs itself as a PreToolUse hook on Bash in ~/.claude/settings.json,
# and unpacks its filter library into ~/.config/snip. The settings file is
# bind-mounted from the host and the filters are not, so this runs every start.
# It is idempotent: repeated runs leave a single hook entry.
if [[ "${SNIP_OFF:-0}" == "1" ]]; then
    snip init --uninstall >/dev/null 2>&1
    echo -e "\033[33msnip disabled — shell output reaches Claude unfiltered.\033[0m"
elif snip init >/dev/null 2>&1; then
    echo -e "\033[32msnip active — verbose shell output is filtered ($(snip gain 2>/dev/null | grep -oE '[0-9.]+[KM]? tokens saved' | head -1 || echo 'no history yet')).\033[0m"
else
    echo -e "\033[33mCould not install the snip hook — continuing without it.\033[0m"
fi

# ponytail (opt-in via --ponytail) is a plugin stored in the bind-mounted
# ~/.claude, so it would persist into later sessions. Enable it only when asked
# and disable it otherwise.
if [[ "${PONYTAIL:-0}" == "1" ]]; then
    if claude plugin marketplace add DietrichGebert/ponytail >/dev/null 2>&1 \
        && { claude plugin install ponytail@ponytail >/dev/null 2>&1 || claude plugin enable ponytail@ponytail >/dev/null 2>&1; }; then
        echo -e "\033[32mponytail enabled — Claude is biased toward minimal code.\033[0m"
    else
        echo -e "\033[33mCould not install ponytail — continuing without it.\033[0m"
    fi
else
    claude plugin disable ponytail@ponytail >/dev/null 2>&1 || true
fi

if [[ -n "${RUN_CMD:-}" ]]; then exec bash -c "$RUN_CMD"; fi

exec claude --mcp-config /etc/claude/mcp-servers.json "$@"
