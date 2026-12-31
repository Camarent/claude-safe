# Base image: node, git, gh, browser, python/uv + QA tools, ctags, JS/Python language
# servers, snip, gitleaks, claude-code.
# Optional toolchains (cpp, rust) are layered on top by run.sh --with,
# see profiles/*.Dockerfile.
# Base pinned by digest (multi-arch index of the node:lts-trixie-slim tag); bump the digest to update.
FROM node:lts-trixie-slim@sha256:abe7e5a82b61a8ef67b315b85497c9e65173387ccf2f4a029248184b8e020be5

# apt versions float with the trixie-slim base; pinning them breaks on each security update.
# hadolint ignore=DL3008
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    curl \
    ca-certificates \
    ripgrep \
    tinyproxy \
    iptables \
    procps \
    less \
    jq \
    gnupg \
    zstd \
    xvfb \
    python3 \
    python3-venv \
    python3-pip \
    universal-ctags \
    fontconfig fonts-dejavu-core fonts-liberation2 fonts-noto-core fonts-noto-color-emoji \
    fonts-noto-cjk \
    && fc-cache -f \
    && rm -rf /var/lib/apt/lists/*

# apt versions float with the trixie-slim base; pinning them breaks on each security update.
# hadolint ignore=DL3008
RUN install -d -m 755 /etc/apt/keyrings \
    && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
    && apt-get update && apt-get install -y --no-install-recommends gh \
    && rm -rf /var/lib/apt/lists/*

# Browser stack for reading dynamically-rendered pages (Maps reviews, SPAs, and
# anything that only exists after JS runs).
#
# Headful Chrome under Xvfb, NOT --headless: headless is the single loudest
# bot-detection signal, and a virtual display costs almost nothing here.
# Google ships Chrome for linux amd64 only, so arm64 falls back to Chromium.
# apt versions float with the trixie-slim base; pinning them breaks on each security update.
# hadolint ignore=DL3008
RUN apt-get update \
    && case "$(dpkg --print-architecture)" in \
        amd64) \
            curl -fsSL -o /tmp/google-chrome.pub https://dl.google.com/linux/linux_signing_key.pub \
            && gpg --dearmor -o /etc/apt/keyrings/google-chrome.gpg /tmp/google-chrome.pub \
            && rm -f /tmp/google-chrome.pub \
            && echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/google-chrome.gpg] https://dl.google.com/linux/chrome/deb/ stable main" \
              > /etc/apt/sources.list.d/google-chrome.list \
            && apt-get update \
            && apt-get install -y --no-install-recommends google-chrome-stable \
            && ln -sf /usr/bin/google-chrome-stable /usr/local/bin/browser ;; \
        *) \
            apt-get install -y --no-install-recommends chromium \
            && ln -sf /usr/bin/chromium /usr/local/bin/browser ;; \
    esac \
    && rm -rf /var/lib/apt/lists/*

# Google's own CDP-backed MCP server: navigate, click, read the DOM after
# hydration, screenshot, tail the console.
# Not pinned (owner decision 2026-11-26): each image build installs the latest. Set the ARG to a version to pin.
ARG CHROME_DEVTOOLS_MCP_VERSION=latest
RUN npm install -g "chrome-devtools-mcp@${CHROME_DEVTOOLS_MCP_VERSION}"

COPY mcp-servers.json /etc/claude/mcp-servers.json

# uv installer: versioned release asset, checked by sha256 before it runs (no pipe to sh).
ARG UV_VERSION=0.13.12
ARG UV_INSTALLER_SHA256=51781aafe6950cc659f79873e1bdca55fbb9da6e0ef650bf98093a0f0aaaf453
ENV UV_INSTALL_DIR=/usr/local/bin
RUN curl -fsSL -o /tmp/uv-installer.sh "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-installer.sh" \
    && echo "${UV_INSTALLER_SHA256}  /tmp/uv-installer.sh" > /tmp/uv-installer.sha256 \
    && sha256sum -c /tmp/uv-installer.sha256 \
    && rm -f /tmp/uv-installer.sha256 \
    && sh /tmp/uv-installer.sh \
    && rm -f /tmp/uv-installer.sh

# snip — filters verbose shell output before it reaches the context window.
# It installs as a PreToolUse hook on Bash: it runs the command itself, applies a
# declarative YAML filter, and returns the condensed result. Measured in this
# image: find -type f 127KB -> 1.9KB, grep -rn 390KB -> 5.3KB, git diff -96%.
# Non-zero exits keep their real stderr and exit code, so failures stay readable.
# Pinned 2026-11-05; the tarball is checked by its sha256 per architecture (values in pins.md).
ARG SNIP_VERSION=0.27.0
ARG SNIP_SHA256_AMD64=59659bea445f95be73b3084c249653c973148bac30674861aa35d8446bf92bf5
ARG SNIP_SHA256_ARM64=255eb1a9cdf764f211a58a653e93d9ce5744a01de293ca9ba25b5255ac1498f9
RUN case "$(dpkg --print-architecture)" in \
        amd64) snipArch=amd64; snipSha="${SNIP_SHA256_AMD64}" ;; \
        arm64) snipArch=arm64; snipSha="${SNIP_SHA256_ARM64}" ;; \
        *) echo "unsupported arch for snip: $(dpkg --print-architecture)" >&2; exit 1 ;; \
    esac \
    && curl -fsSL -o /tmp/snip.tar.gz \
       "https://github.com/edouard-claude/snip/releases/download/v${SNIP_VERSION}/snip_${SNIP_VERSION}_linux_${snipArch}.tar.gz" \
    && echo "${snipSha}  /tmp/snip.tar.gz" > /tmp/snip.sha256 \
    && sha256sum -c /tmp/snip.sha256 \
    && rm -f /tmp/snip.sha256 \
    && tar -xzf /tmp/snip.tar.gz -C /tmp \
    && install -m 755 /tmp/snip /usr/local/bin/snip \
    && rm -f /tmp/snip.tar.gz /tmp/snip

# gitleaks — scans repos/files for committed secrets (`gitleaks detect`, `gitleaks dir`).
# Pinned 2026-11-05; the tarball is checked by its sha256 per architecture (values in pins.md).
ARG GITLEAKS_VERSION=8.30.1
ARG GITLEAKS_SHA256_X64=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
ARG GITLEAKS_SHA256_ARM64=e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080
RUN case "$(dpkg --print-architecture)" in \
        amd64) gitleaksArch=x64; gitleaksSha="${GITLEAKS_SHA256_X64}" ;; \
        arm64) gitleaksArch=arm64; gitleaksSha="${GITLEAKS_SHA256_ARM64}" ;; \
        *) echo "unsupported arch for gitleaks: $(dpkg --print-architecture)" >&2; exit 1 ;; \
    esac \
    && curl -fsSL -o /tmp/gitleaks.tar.gz "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_${gitleaksArch}.tar.gz" \
    && echo "${gitleaksSha}  /tmp/gitleaks.tar.gz" > /tmp/gitleaks.sha256 \
    && sha256sum -c /tmp/gitleaks.sha256 \
    && rm -f /tmp/gitleaks.sha256 \
    && mkdir /tmp/gitleaks \
    && tar -xzf /tmp/gitleaks.tar.gz -C /tmp/gitleaks gitleaks \
    && install -m 755 /tmp/gitleaks/gitleaks /usr/local/bin/gitleaks \
    && rm -rf /tmp/gitleaks /tmp/gitleaks.tar.gz \
    && gitleaks version

# Python QA tools, each isolated by uv in /opt/uv-tools with
# its bin linked into /usr/local/bin, so they are on PATH and live outside every project.
# python3-venv + pip because PEP 668 blocks system pip, so projects make their own venvs.
# Pinned (2026-11-05): coverage/pip-audit/bandit/vulture/lizard match the EXTRA-TOOLS.md rows; bump both together.
ARG COVERAGE_VERSION=7.18.0
ARG PIP_AUDIT_VERSION=2.10.1
ARG BANDIT_VERSION=1.9.4
ARG VULTURE_VERSION=2.16
ARG LIZARD_VERSION=1.26.1
ARG RUFF_VERSION=0.17.6
ARG PYTEST_VERSION=9.2.0
ARG PYTEST_COV_VERSION=7.1.0
RUN UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin sh -c '\
    uv tool install "coverage${COVERAGE_VERSION:+==$COVERAGE_VERSION}" \
    && uv tool install "pip-audit${PIP_AUDIT_VERSION:+==$PIP_AUDIT_VERSION}" \
    && uv tool install "bandit${BANDIT_VERSION:+==$BANDIT_VERSION}" \
    && uv tool install "vulture${VULTURE_VERSION:+==$VULTURE_VERSION}" \
    && uv tool install "lizard${LIZARD_VERSION:+==$LIZARD_VERSION}" \
    && uv tool install "ruff${RUFF_VERSION:+==$RUFF_VERSION}" \
    && uv tool install "pytest${PYTEST_VERSION:+==$PYTEST_VERSION}" --with "pytest-cov${PYTEST_COV_VERSION:+==$PYTEST_COV_VERSION}"' \
    && coverage --version && pip-audit --version && bandit --version \
    && vulture --version && lizard --version && ruff --version && pytest --version && pytest --help > /tmp/pytest-help.txt && grep -q -- --cov /tmp/pytest-help.txt && rm -f /tmp/pytest-help.txt && ctags --version

# Language servers for code navigation (go to definition, find references, symbols).
# JS/TS and Python live here so every profile has them; clangd is in profiles/cpp and
# rust-analyzer in profiles/rust. typescript 7 is the native port: its own LSP is `tsc --lsp --stdio` (no tsserver.js, no typescript-language-server). pyright (Microsoft) is the Python server.
ARG PYRIGHT_VERSION=1.1.414
ARG TYPESCRIPT_VERSION=7.0.2
RUN npm install -g "pyright@${PYRIGHT_VERSION}" "typescript@${TYPESCRIPT_VERSION}" \
    && pyright --version && tsc --version

# Semantic code search (local.py find): fastembed (Qdrant, ONNX, CPU) + the small bge-small-en-v1.5 model, baked in so find works offline.
# Own venv so the system python stays clean; local.py re-executes under it. Version pinned to what was tested.
ARG FASTEMBED_VERSION=0.9.1
ARG NUMPY_VERSION=2.6.0
ARG ASK_MODEL_REVISION=aa8f8b060edb00e03bfdd08813a2949946c8ba55
ENV ASK_CODE_PY=/opt/ask-venv/bin/python ASK_MODEL_PATH=/opt/ask-model HF_HUB_OFFLINE=1
RUN uv venv -q /opt/ask-venv && uv pip install -q --python /opt/ask-venv/bin/python "fastembed==${FASTEMBED_VERSION}" "numpy==${NUMPY_VERSION}" \
    && HF_HUB_OFFLINE=0 HF_HOME=/tmp/hf /opt/ask-venv/bin/python -c "import sys; from huggingface_hub import snapshot_download; snapshot_download('qdrant/bge-small-en-v1.5-onnx-q', revision=sys.argv[1], local_dir='/opt/ask-model')" "$ASK_MODEL_REVISION" \
    && /opt/ask-venv/bin/python -c "from fastembed import TextEmbedding; list(TextEmbedding('BAAI/bge-small-en-v1.5', specific_model_path='/opt/ask-model', local_files_only=True).embed(['ok']))" \
    && rm -rf /tmp/hf && chmod -R a+rX /opt/ask-venv /opt/ask-model

# JS audit tools (EXTRA-TOOLS.md rows, versions pinned to the vetted ones). xtools.py finds them in
# /opt/jstools/node_modules/.bin, so a session only installs a row that is newer or missing.
ARG KNIP_VERSION=6.51.0
ARG JSCPD_VERSION=5.4.3
ARG MADGE_VERSION=8.0.0
ARG ESLINT_VERSION=10.16.0
RUN npm i --prefix /opt/jstools --ignore-scripts "knip@${KNIP_VERSION}" "jscpd@${JSCPD_VERSION}" "madge@${MADGE_VERSION}" "eslint@${ESLINT_VERSION}" \
    && chown -R node:node /opt/jstools \
    && /opt/jstools/node_modules/.bin/knip --version && /opt/jstools/node_modules/.bin/eslint --version

# project tooling (base: Python and JS go here, other toolchains in profiles).
# mypy and the Hugging Face CLI (`hf`) are isolated by uv like the QA tools; esbuild, web-ext (run/lint a Firefox
# extension) and vsce (package a VS Code extension) are global npm tools. Pinned 2026-11-11.
ARG MYPY_VERSION=2.4.1
ARG HUGGINGFACE_HUB_VERSION=2.5.0
ARG ESBUILD_VERSION=0.28.2
ARG WEB_EXT_VERSION=10.9.0
ARG VSCE_VERSION=4.1.1
RUN UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin sh -c '\
    uv tool install "mypy==${MYPY_VERSION}" \
    && uv tool install "huggingface_hub[cli]==${HUGGINGFACE_HUB_VERSION}"' \
    && npm install -g "esbuild@${ESBUILD_VERSION}" "web-ext@${WEB_EXT_VERSION}" "@vscode/vsce@${VSCE_VERSION}" \
    && mypy --version && (hf version || hf --help) && esbuild --version && web-ext --version && vsce --version

# Claude Code CLI: this pinned version is the build-time install and the offline fallback. At run time
# entrypoint.sh updates Claude Code to the latest version on every container start; bump the ARG to change the fallback.
ARG CLAUDE_CODE_VERSION=2.1.332
RUN npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}"

# `lp` = short alias for the code-navigation / local-model entry point: every argument is forwarded
# unchanged, so `lp find "q"` is `python3 -I /root/.claude/tools/search/local.py find "q"` (the tool itself
# is in the mounted .claude, so tool updates need no rebuild).
RUN printf '#!/bin/sh\nexec python3 -I /root/.claude/tools/search/local.py "$@"\n' > /usr/local/bin/lp && chmod 755 /usr/local/bin/lp

# The cs-* wrappers (paths.json) live in the mounted ~/.claude/bin; only that folder is on the container PATH, never bin-host.
ENV PATH=/root/.claude/bin:$PATH

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

WORKDIR /workspace

ENTRYPOINT ["entrypoint.sh"]
