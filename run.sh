#!/usr/bin/env bash
set -euo pipefail

imageName="claude-safe"
scriptDir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
dockerfilePath="$scriptDir"
pipelineSrcDir="$scriptDir/agent-pipeline"
# The pre-move source dir: the legacy migration below reads the old untracked state from it.
legacySrcDir="$scriptDir/.claude"
# Top-level items of pipelineSrcDir mounted read-only into the container home.
installItems=(agents bin commands git practices skills tools CLAUDE.md EXTRA-TOOLS.md ORCHESTRATOR.md paths.json)
# Container home lives outside the checkout: the state dir is mounted at /root.
stateDir="${CLAUDE_SAFE_HOME:-$HOME/.config/claude-safe/home}"
browserProfileDir="$scriptDir/browser-profile"

# Add folders you always trust here, e.g. "~/projects"
trustedPaths=(
)

sensitivePaths=(
    "/"
    "/root"
    "/home"
    "/etc"
    "/usr"
    "$HOME"
    "$HOME/Documents"
    "$HOME/Desktop"
)

scratchDir="$scriptDir/scratch"

# Default: mount an empty scratch dir, so an accidental bare `claude-safe`
# never exposes a real project. Pass --here to mount $PWD instead.
mountMode="scratch"
forceRebuild=false
profiles=()
snipOff=false
ponytailOn=false
gpuOn=false
noSecrets=false
withGhToken=false
withCloudflareToken=false
firewallOn=false
claudeArgs=()
compactWindow=""
runCmd=""
publishPorts=()
usage() {
    local f p desc
    cat <<HELP
Usage: claude-safe [--here] [--with PROFILES] [--rebuild] [--compact N] [--no-snip] [--ponytail] [--no-secrets] [--with-gh-token] [--with-cloudflare-token] [--firewall] [--help] [-- CLAUDE_ARGS...]

  --here           mount the current folder (default: empty scratch dir)
  --cmd STRING     run STRING with bash instead of the agent TUI 
  --no-secrets     don't pass GH/Cloudflare tokens or mount the browser profile
  --with-gh-token  forward the host's GH_TOKEN (or GITHUB_TOKEN, or 'gh auth token') and git name/email into the session; off by default, on if ~/.config/claude-safe/forward-gh exists
  --with-cloudflare-token
                   forward the host's CLOUDFLARE_API_TOKEN into the session; off by default
  --firewall       restrict outbound network to the hosts in firewall-allow.txt (plus ~/.config/claude-safe/firewall-allow.txt); off by default
  --                everything after is passed to claude (e.g. -- -p "prompt");
                   without a terminal the container runs non-interactively
  --with a,b       add toolchain profiles on top of the base image, plus the run features below
  --rebuild        rebuild the base image and all profile images first
  --compact N      hard auto-compact window, e.g. 150k or 200000 (100k-1M; default: auto)
  --publish PORT   publish container port PORT on the host loopback only (127.0.0.1:PORT); repeatable
  --no-snip        disable snip output filtering
  --ponytail       enable the ponytail plugin (minimal-code bias); off by default, disabled again on other runs
  -h, --help       show this help

Profiles and features (--with, comma-separated or repeated):
HELP
    for f in "$scriptDir"/profiles/*.Dockerfile; do
        p="$(basename "$f" .Dockerfile)"
        desc="$(sed -n 's/^# desc: *//p' "$f" | head -n1)"
        printf '  %-8s %s\n' "$p" "$desc"
    done
    cat <<HELP
  gpu      (feature, no image) pass all NVIDIA GPUs into the container (needs nvidia-container-toolkit)

Examples:
  claude-safe --here --with rust
  claude-safe --here --with rust,cpp
HELP
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -h|--help) usage; exit 0 ;;
        --here)    mountMode="here"; shift ;;
        --rebuild) forceRebuild=true; shift ;;
        --cmd)
            [[ $# -ge 2 ]] || { echo -e "\033[31m--cmd needs a command string\033[0m"; exit 1; }
            runCmd="$2"; shift 2 ;;
        --with)
            [[ $# -ge 2 ]] || { echo -e "\033[31m--with needs a list, e.g. --with rust,cpp\033[0m"; exit 1; }
            IFS=',' read -r -a _w <<< "$2"; profiles+=("${_w[@]}"); shift 2 ;;
        --compact)
            [[ $# -ge 2 ]] || { echo -e "\033[31m--compact needs a size, e.g. --compact 150k\033[0m"; exit 1; }
            compactWindow="$2"; shift 2 ;;
        --publish)
            [[ $# -ge 2 && "$2" =~ ^[0-9]+$ ]] || { echo -e "\033[31m--publish needs a port number\033[0m"; exit 1; }
            publishPorts+=(-p "127.0.0.1:$2:$2"); shift 2 ;;
        --no-snip) snipOff=true; shift ;;
        --ponytail) ponytailOn=true; shift ;;
        --no-secrets) noSecrets=true; shift ;;
        --with-gh-token) withGhToken=true; shift ;;
        --with-cloudflare-token) withCloudflareToken=true; shift ;;
        --firewall) firewallOn=true; shift ;;
        --) shift; claudeArgs=("$@"); break ;;
        *)
            echo -e "\033[31mUnknown argument '$1'.\033[0m"; usage; exit 1
            ;;
    esac
done

# Run features chosen through --with: `gpu` has no image.
imageProfiles=()
for p in "${profiles[@]}"; do
    case "$p" in
        gpu) gpuOn=true ;;
        *) imageProfiles+=("$p") ;;
    esac
done
profiles=("${imageProfiles[@]}")

if [[ "$mountMode" == "here" ]]; then
    currentPath="$(pwd)"

    isTrusted=false
    for p in "${trustedPaths[@]}"; do
        [[ -z "$p" ]] && continue
        if [[ "$currentPath" == "$p" || "$currentPath" == "$p"/* ]]; then
            isTrusted=true
            break
        fi
    done

    isSensitive=false
    if [[ "$isTrusted" == false ]]; then
        for p in "${sensitivePaths[@]}"; do
            if [[ "$currentPath" == "$p" ]]; then
                isSensitive=true
                break
            fi
        done
        # Also refuse any top-level folder directly under $HOME (e.g. ~/workspace,
        # ~/Downloads) — forces you to cd into an actual project subfolder.
        if [[ "$(dirname "$currentPath")" == "$HOME" ]]; then
            isSensitive=true
        fi
    fi

    if [[ "$isSensitive" == true ]]; then
        echo -e "\033[31mRefusing to mount '$currentPath' — navigate to a project folder first.\033[0m"
        exit 1
    fi

    mountPath="$currentPath"
    echo -e "\033[33mMounting current folder: $mountPath\033[0m"
else
    mkdir -p "$scratchDir"
    mountPath="$scratchDir"
    echo -e "\033[33mNo folder mounted (scratch dir only) — run 'claude-safe --here' to mount $(pwd).\033[0m"
fi

if ! docker info >/dev/null 2>&1; then
    echo -e "\033[31mDocker is not responding. Start the engine: sudo systemctl start docker\033[0m"
    exit 1
fi

# Image = base + optional toolchain layers, chained one profile at a time
# (claude-safe -> claude-safe:cpp -> claude-safe:cpp-rust). Profiles are sorted
# and de-duplicated so --with rust,cpp and --with cpp,rust share one image, and
# the shared prefix layers are reused between combinations.
declare -A builtTags=()
buildImage() { # tag, dockerfile, extra docker build args...
    local tag="$1" file="$2"; shift 2
    [[ -n "${builtTags[$tag]:-}" ]] && return 0
    # --no-cache so unpinned "latest" lookups actually re-run. --pull only for
    # the base image: profile bases are local tags, not in any registry.
    local cacheArgs=()
    if [[ "$forceRebuild" == true ]]; then
        cacheArgs=(--no-cache)
        [[ "$tag" == "claude-safe" ]] && cacheArgs+=(--pull)
    fi
    if [[ "$forceRebuild" == true ]] || [[ -z "$(docker images -q "$tag" 2>/dev/null)" ]]; then
        echo -e "\033[36mBuilding $tag...\033[0m"
        docker build "${cacheArgs[@]}" -t "$tag" -f "$file" "$@" "$dockerfilePath"
        builtTags[$tag]=1
    fi
}

# Build the image for a sorted, de-duplicated profile list, one layer per
# profile; sets $chainImage to the final tag.
buildChain() { # profile names...
    local p prev chain="" list=()
    # Order: sorted, with each profile's "# requires: a b" lines (transitively)
    # placed before it, so every caller (--with, --rebuild's per-profile and
    # combination passes) gets them built first.
    addProfile() { # name
        local n="$1" reqFile r
        [[ " ${list[*]} " == *" $n "* ]] && return 0
        reqFile="$dockerfilePath/profiles/$n.Dockerfile"
        if [[ -f "$reqFile" ]]; then
            for r in $(sed -n 's/^# requires: *//p' "$reqFile" | head -n1); do
                addProfile "$r"
            done
        fi
        list+=("$n")
    }
    while read -r p; do addProfile "$p"; done < <(printf '%s\n' "$@" | sort -u)
    for p in "${list[@]}"; do
        if [[ ! -f "$dockerfilePath/profiles/$p.Dockerfile" ]]; then
            echo -e "\033[31mUnknown profile '$p'. Available: $(cd "$dockerfilePath/profiles" && ls *.Dockerfile | sed 's/\.Dockerfile//' | paste -sd, -)\033[0m"
            exit 1
        fi
        prev="claude-safe${chain:+:$chain}"
        chain="${chain:+$chain-}$p"
        buildImage "claude-safe:$chain" "$dockerfilePath/profiles/$p.Dockerfile" --build-arg "BASE=$prev"
    done
    chainImage="claude-safe${chain:+:$chain}"
}

buildImage "$imageName" "$dockerfilePath/Dockerfile"

# --rebuild refreshes every profile image, not just the requested ones: each
# available profile on its own, plus any combination image built earlier.
if [[ "$forceRebuild" == true ]]; then
    for f in "$dockerfilePath"/profiles/*.Dockerfile; do
        buildChain "$(basename "$f" .Dockerfile)"
    done
    while read -r tag; do
        [[ "$tag" == *-* ]] || continue
        IFS='-' read -r -a _c <<< "$tag"
        buildChain "${_c[@]}"
    done < <(docker images --format '{{.Tag}}' claude-safe | grep -v '^<none>$' | awk '{print gsub(/-/,"-") " " $0}' | sort -n | cut -d' ' -f2)
fi

if [[ ${#profiles[@]} -gt 0 ]]; then
    mapfile -t profiles < <(printf '%s\n' "${profiles[@]}" | sort -u)
    buildChain "${profiles[@]}"
    imageName="$chainImage"
fi

# Legacy migration: older runs kept the container home's untracked state (credentials,
# home json, backups, projects) inside the checkout's pipeline source dir. Once per state
# dir, that state is copied into the state dir (cp -an: never overwrites) and the originals
# move to a legacy-home dir under $HOME/.config/claude-safe. The marker is written last,
# so an interrupted run reruns safely.
legacyMarker="$stateDir/.migrated-from-repo"
credentialsName=".credentials.json"
settingsName="settings.json"
rulesAndSettings=(CLAUDE.md settings.json)
pipelineRel="${legacySrcDir#"$scriptDir"/}"

# Top-level names under legacySrcDir that git tracks; the install item list when git cannot answer.
legacyTrackedNames() {
    local path trackedPaths
    if ! trackedPaths="$(git -C "$scriptDir" ls-files -- "$pipelineRel" 2>/dev/null)"; then
        printf '%s\n' "${installItems[@]}"
        return 0
    fi
    while IFS= read -r path; do
        path="${path#"$pipelineRel"/}"
        printf '%s\n' "${path%%/*}"
    done <<< "$trackedPaths"
}

# Target dir in the state dir for a legacy item: the home json sits at the home root, the rest under .claude.
legacyTargetDir() {
    if [[ "$1" == "$(basename "$homeJson")" ]]; then
        printf '%s\n' "$stateDir"
    else
        printf '%s\n' "$stateDir/.claude"
    fi
}

# Runs inside `migrateLegacyHome || ...`, where set -e is off: every step that can fail returns 1 explicitly.
migrateLegacyHome() {
    local name tracked stamp legacyDir target known
    local -a trackedNames=() untracked=()
    if [[ -f "$legacyMarker" ]]; then
        if [[ -e "$legacySrcDir/$credentialsName" ]]; then
            echo "claude-safe: $credentialsName reappeared in $legacySrcDir after migration; left unchanged, move it into $stateDir/.claude by hand" >&2
        fi
        return 0
    fi
    [[ -d "$legacySrcDir" ]] || return 0
    mapfile -t trackedNames < <(legacyTrackedNames)
    while IFS= read -r name; do
        known=false
        for tracked in "${trackedNames[@]}"; do
            if [[ "$tracked" == "$name" ]]; then
                known=true
            fi
        done
        if [[ "$known" == false ]]; then
            untracked+=("$name")
        fi
    done < <(ls -A "$legacySrcDir")
    if (( ${#untracked[@]} == 0 )); then
        return 0
    fi
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    legacyDir="$HOME/.config/claude-safe/legacy-home-$stamp"
    mkdir -p "$legacyDir" || return 1
    for name in "${untracked[@]}"; do
        target="$(legacyTargetDir "$name")"
        cp -an "$legacySrcDir/$name" "$target/" || return 1
    done
    for name in "${rulesAndSettings[@]}"; do
        known=false
        for tracked in "${untracked[@]}"; do
            if [[ "$tracked" == "$name" ]]; then
                known=true
            fi
        done
        if [[ -e "$legacySrcDir/$name" && "$known" == false ]]; then
            cp -an "$legacySrcDir/$name" "$stateDir/.claude/" || return 1
        fi
    done
    for name in "${untracked[@]}"; do
        mv "$legacySrcDir/$name" "$legacyDir/" || return 1
    done
    echo "claude-safe: legacy home moved out of $legacySrcDir to $legacyDir"
    printf '%s\n' "$stamp" > "$legacyMarker" || return 1
}

# Seeds the container's settings.json from the pipeline template when the state dir has none,
# so the cs-cmd-guard hooks are on. A file already there is never changed: without the guard
# hook it only gets a warning. Runs after the legacy migration, so a legacy file wins.
seedSettingsFromTemplate() {
    local homeSettings="$stateDir/.claude/$settingsName"
    local template="$pipelineSrcDir/$settingsName"
    if [[ -e "$homeSettings" || -L "$homeSettings" ]]; then
        if ! grep -q "cs-cmd-guard" "$homeSettings"; then
            echo "claude-safe: $homeSettings has no cs-cmd-guard hook, so the guard hooks are missing; compare with the template $template and add them by hand (left unchanged)" >&2
        fi
        return 0
    fi
    if [[ ! -f "$template" ]]; then
        echo "claude-safe: no $settingsName template at $template; the container home gets no guard hooks" >&2
        return 0
    fi
    cp "$template" "$homeSettings" || return 1
}

# A symlinked .claude would send the migration and the settings seed into its target: refuse before any mkdir or cp.
if [[ -L "$stateDir/.claude" ]]; then
    echo "claude-safe: $stateDir/.claude is a symlink; refusing to write through it. Replace it with a real directory and rerun (the link target is left unchanged)" >&2
    exit 1
fi

# Ensure the container home exists; Claude keeps its own .claude dir inside it
mkdir -p "$stateDir/.claude"
homeJson="$stateDir/.claude.json"
migrateLegacyHome || { echo "claude-safe: legacy home migration failed; no marker written, fix the cause and rerun" >&2; exit 1; }
seedSettingsFromTemplate || { echo "claude-safe: copying the settings.json template into $stateDir/.claude failed; fix the cause and rerun" >&2; exit 1; }

# Persist the browser profile across runs: cookies, logins and dismissed consent
# banners survive --rm, so sites see a returning visitor rather than a fresh one.
# The path below is chrome-devtools-mcp's own default profile location — it has
# no flag to relocate it, so the mount has to land exactly there.
mkdir -p "$browserProfileDir"

# Restore .claude.json from latest backup if missing (Claude stores auth/theme state here)
if [[ ! -f "$homeJson" ]]; then
    latestBackup="$(ls -t "$stateDir/.claude/backups" 2>/dev/null | head -n1 || true)"
    if [[ -n "$latestBackup" ]]; then
        cp "$stateDir/.claude/backups/$latestBackup" "$homeJson"
    else
        # No backup either — seed an empty file so the bind mount below
        # attaches a file, not a directory.
        echo '{}' > "$homeJson"
    fi
fi

# Each run gets its own container, so several sessions can run side by side
# (one per terminal tab) without the newest one killing the others.
sessionName="claude-safe-$(date +%Y%m%d-%H%M%S)-$$"

# Chrome locks its profile to a single running browser, and the entrypoint
# clears stale locks on start — so two sessions on the shared profile would
# trample each other. Only the first concurrent session gets the persistent
# profile; any extra ones use a throwaway profile inside their own container.
browserProfileArgs=()
if [[ -z "$(docker ps -q --filter label=claude-safe.browser-profile=shared)" ]]; then
    browserProfileArgs=(
        --label claude-safe.browser-profile=shared
        -v "$browserProfileDir:/root/.cache/chrome-devtools-mcp/chrome-profile"
    )
else
    echo -e "\033[33mAnother session holds the browser profile — this one uses a temporary profile (no saved logins).\033[0m"
fi

# Tokens are opt-in: no token reaches the container unless its flag is given.
# --with-gh-token forwards the host's GH_TOKEN (or GITHUB_TOKEN) for the session
# only (gh reads GH_TOKEN natively) — nothing persists after --rm.
#
# Per-user default: if the marker file below exists, GitHub forwarding is on without the flag.
# The file lives outside this repo, so a fresh clone keeps the opt-in default.
ghForwardMarker="$HOME/.config/claude-safe/forward-gh"
[[ -f "$ghForwardMarker" ]] && withGhToken=true
ghTokenArgs=()
if [[ "$withGhToken" == true ]]; then
    ghToken="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
    # No env token: ask the host gh CLI (keyring login).
    if [[ -z "$ghToken" ]] && command -v gh >/dev/null 2>&1; then
        ghToken="$(gh auth token 2>/dev/null || true)"
    fi
    if [[ -n "$ghToken" ]]; then
        export GH_TOKEN="$ghToken"  # docker reads the value from this env; "-e NAME=value" would show it in ps and docker inspect
        ghTokenArgs=(-e GH_TOKEN)
    else
        echo "claude-safe: GitHub forwarding is on but no GH_TOKEN, GITHUB_TOKEN or 'gh auth token' found; no GitHub token forwarded" >&2
    fi
    # Git author and committer from the host git config (names only, not secrets).
    gitName="$(git config --global user.name 2>/dev/null || true)"
    gitEmail="$(git config --global user.email 2>/dev/null || true)"
    if [[ -n "$gitName" ]]; then
        ghTokenArgs+=(-e "GIT_AUTHOR_NAME=$gitName" -e "GIT_COMMITTER_NAME=$gitName")
    fi
    if [[ -n "$gitEmail" ]]; then
        ghTokenArgs+=(-e "GIT_AUTHOR_EMAIL=$gitEmail" -e "GIT_COMMITTER_EMAIL=$gitEmail")
    fi
fi

# --with-cloudflare-token forwards the host's CLOUDFLARE_API_TOKEN (wrangler and the API read it natively).
cfTokenArgs=()
if [[ "$withCloudflareToken" == true && -n "${CLOUDFLARE_API_TOKEN:-}" ]]; then
    export CLOUDFLARE_API_TOKEN  # docker reads the value from this env; "-e NAME=value" would show it in ps and docker inspect
    cfTokenArgs=(-e CLOUDFLARE_API_TOKEN)
elif [[ "$withCloudflareToken" == true ]]; then
    echo "claude-safe: --with-cloudflare-token given but CLOUDFLARE_API_TOKEN is empty; no Cloudflare token forwarded" >&2
fi

# Second Claude account for the pipeline's headless `claude -p` sessions only
# (pipeline/claude.py turns it into CLAUDE_CODE_OAUTH_TOKEN per session). The
# interactive session keeps its own login. Token comes from `claude setup-token`
# run as that account; kept outside this repo.
plTokenFile="$HOME/.config/claude-safe/pipeline-claude-token"
plToken="${PIPELINE_CLAUDE_TOKEN:-}"
if [[ -z "$plToken" && -f "$plTokenFile" ]]; then
    plToken="$(<"$plTokenFile")"
fi

plTokenArgs=()
if [[ -n "$plToken" ]]; then
    export PIPELINE_CLAUDE_TOKEN="$plToken"  # docker reads the value from this env; "-e NAME=value" would show it in ps and docker inspect
    plTokenArgs=(-e PIPELINE_CLAUDE_TOKEN)
fi

# Unattended runs: no tokens, no logged-in browser profile.
if [[ "$noSecrets" == true ]]; then
    ghTokenArgs=()
    cfTokenArgs=()
    plTokenArgs=()
    browserProfileArgs=()
fi

# Escape hatch: snip rewrites and filters the output of every shell command, so
# keep a one-flag way to take it back out of the loop when debugging.
snipArgs=()
if [[ "$snipOff" == true ]]; then
    snipArgs=(-e "SNIP_OFF=1")
fi

# ponytail lives in the bind-mounted ~/.claude, so the entrypoint must know
# every run whether to enable or disable it.
ponytailArgs=(-e "PONYTAIL=$([[ "$ponytailOn" == true ]] && echo 1 || echo 0)")

# Hard auto-compact window for this session. The env var takes precedence over
# any autoCompactWindow in settings.json; claude validates the value itself.
compactArgs=()
if [[ -n "$compactWindow" ]]; then
    compactArgs=(-e "CLAUDE_CODE_AUTO_COMPACT_WINDOW=${compactWindow}")
fi

gpuArgs=()
if [[ "$gpuOn" == true ]]; then
    gpuArgs=(--gpus all)
fi

# --firewall: egress filter for this session. The hosts are the tracked firewall-allow.txt
# plus the user's ~/.config/claude-safe/firewall-allow.txt, merged into a temp file that is
# mounted read-only and removed on exit. NET_ADMIN lets the entrypoint program iptables.
firewallArgs=()
if [[ "$firewallOn" == true ]]; then
    firewallTracked="$scriptDir/firewall-allow.txt"
    firewallUserFile="$HOME/.config/claude-safe/firewall-allow.txt"
    firewallSources=("$firewallTracked")
    if [[ -f "$firewallUserFile" ]]; then
        firewallSources+=("$firewallUserFile")
    fi
    firewallList="$(mktemp)"
    trap 'rm -f "$firewallList"' EXIT
    chmod 0644 "$firewallList"
    # Tracked lines first, then user lines; comments, blanks and surrounding spaces dropped; duplicates removed.
    awk '{ sub(/#.*/, ""); gsub(/^[ \t\r]+|[ \t\r]+$/, ""); if ($0 != "" && !seen[$0]++) print }' "${firewallSources[@]}" > "$firewallList"
    # The rules are IPv4 only: disable IPv6 in the container so a direct IPv6 connection cannot bypass the allowlist.
    firewallArgs=(--cap-add NET_ADMIN -e CLAUDE_SAFE_FIREWALL=1 -v "$firewallList:/etc/claude-safe/firewall-allow.txt:ro" --sysctl net.ipv6.conf.all.disable_ipv6=1)
fi

# Per-mode mounts.
shmSize="1g"
# The state dir is the container home; the pipeline source items are mounted
# read-only over it, so the container cannot write into the checkout.
homeArgs=(-v "$stateDir:/root")
homeJsonArgs=(-v "$homeJson:/root/.claude.json")
for item in "${installItems[@]}"; do
    if [[ -e "$pipelineSrcDir/$item" ]]; then
        homeArgs+=(-v "$pipelineSrcDir/$item:/root/.claude/$item:ro")
    fi
done
# Per-PC files (untracked, in the claude-safe config dir of this home): mounted read-only only when they exist.
localGitconfig="$HOME/.config/claude-safe/gitconfig"
localOverlay="$HOME/.config/claude-safe/settings-overlay"
if [[ -f "$localGitconfig" ]]; then
    homeArgs+=(-v "$localGitconfig:/root/.config/claude-safe/gitconfig:ro")
fi
if [[ -f "$localOverlay" ]]; then
    homeArgs+=(-v "$localOverlay:/etc/claude-safe/settings-overlay:ro")
fi
homeArgs+=("${homeJsonArgs[@]}")
echo -e "\033[32mStarting sandboxed Claude...\033[0m"

ttyArgs=(-i)
if [[ -t 0 && -t 1 ]]; then
    ttyArgs=(-it)
fi

docker run "${ttyArgs[@]}" --rm --init \
    --name "$sessionName" \
    --label claude-safe=1 \
    --shm-size="$shmSize" \
    -e HOME=/root \
    -e "HOST_UID=$(id -u)" -e "HOST_GID=$(id -g)" \
    -e "RUN_CMD=$runCmd" \
    "${ghTokenArgs[@]}" \
    "${cfTokenArgs[@]}" \
    "${plTokenArgs[@]}" \
    "${snipArgs[@]}" \
    "${ponytailArgs[@]}" \
    "${compactArgs[@]}" \
    "${gpuArgs[@]}" \
    "${firewallArgs[@]}" \
    "${publishPorts[@]}" \
    "${homeArgs[@]}" \
    "${browserProfileArgs[@]}" \
    -v "$scriptDir/entrypoint.sh:/usr/local/bin/entrypoint.sh:ro" \
    -v "$mountPath:/workspace" \
    -w /workspace \
    "$imageName" \
    "${claudeArgs[@]}"
