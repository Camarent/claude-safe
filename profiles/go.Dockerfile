# BASE defaults to the locally built claude-safe image (a local tag, not a registry image, so no digest).
ARG BASE=claude-safe:latest
FROM ${BASE}
# desc: Go, gopls (language server), golangci-lint, deadcode, govulncheck, gcc

# gcc and libc6-dev: cgo and the race detector (`go test -race`) need a C compiler.
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*

# Pinned 2026-12-30. Both tarballs are checked by their sha256 per architecture (values from go.dev/dl and the GitHub release).
ARG GO_VERSION=1.27.5
ARG GO_SHA256_AMD64=174b28eaedab04ef98bf14ee72d24122d14f66fcde618c76028b61d9f88fff91
ARG GO_SHA256_ARM64=6646f0fca41f88090aef3ebbfc2b93a80b33c329f16f8a140302809eea0ebbdb
ARG GOLANGCI_LINT_VERSION=2.16.0
ARG GOLANGCI_LINT_SHA256_AMD64=9bb2f6f4a1d527a30f4dbf185efcb6435e86578f3bef62eb0a476467ca15e758
ARG GOLANGCI_LINT_SHA256_ARM64=528fd13315d32c624407cbd1f8e0193cbb469c3911ff5c998fbc5a40091e1066
# GOTOOLCHAIN=local: a go.mod that asks for a newer Go fails with a clear error instead of fetching a toolchain.
ENV GOTOOLCHAIN=local \
    PATH=/usr/local/go/bin:$PATH
RUN arch="$(dpkg --print-architecture)" \
    && case "$arch" in \
        amd64) goSha="${GO_SHA256_AMD64}"; lintSha="${GOLANGCI_LINT_SHA256_AMD64}" ;; \
        arm64) goSha="${GO_SHA256_ARM64}"; lintSha="${GOLANGCI_LINT_SHA256_ARM64}" ;; \
        *) echo "unsupported arch for Go: $arch" >&2; exit 1 ;; \
    esac \
    && curl -fsSL -o /tmp/go.tar.gz "https://go.dev/dl/go${GO_VERSION}.linux-${arch}.tar.gz" \
    && echo "${goSha}  /tmp/go.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/go.tar.gz -C /usr/local \
    && lint="golangci-lint-${GOLANGCI_LINT_VERSION}-linux-${arch}" \
    && curl -fsSL -o /tmp/lint.tar.gz "https://github.com/golangci/golangci-lint/releases/download/v${GOLANGCI_LINT_VERSION}/${lint}.tar.gz" \
    && echo "${lintSha}  /tmp/lint.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/lint.tar.gz -C /tmp \
    && install -m 755 "/tmp/${lint}/golangci-lint" /usr/local/bin/golangci-lint \
    && rm -rf /tmp/go.tar.gz /tmp/lint.tar.gz "/tmp/${lint}" \
    && go version && golangci-lint version

# Built from source at a pinned version; go checks each module against sum.golang.org.
# govulncheck fetches the Go vulnerability database at run time.
ARG GOPLS_VERSION=0.25.0
ARG GO_TOOLS_VERSION=0.54.0
ARG GOVULNCHECK_VERSION=1.11.0
RUN export GOBIN=/usr/local/bin GOPATH=/tmp/gopath GOCACHE=/tmp/gocache GOFLAGS=-modcacherw \
    && go install "golang.org/x/tools/gopls@v${GOPLS_VERSION}" \
    && go install "golang.org/x/tools/cmd/deadcode@v${GO_TOOLS_VERSION}" \
    && go install "golang.org/x/vuln/cmd/govulncheck@v${GOVULNCHECK_VERSION}" \
    && rm -rf /tmp/gopath /tmp/gocache \
    && gopls version && command -v deadcode govulncheck
