# Security

claude-safe runs Claude Code inside a throwaway Docker container. This page says
what that protects against, what it does not, and how to report a problem.

## Threat model

The container defends the host. Nothing on the host is reachable from inside it
except the folder you explicitly mount. The container is removed when the session
ends (`--rm`).

It does not defend against:

- Anything you mount. A mounted folder is writable by Claude, and the container
  cannot protect its contents.
- Network access without `--firewall`. The container can reach the network, so
  anything sent out of it can leave the machine. With `--firewall`, the container
  stops direct egress from the session user to hosts not in the tracked allowlist
  or the user allowlist file. It does not stop DNS tunnelling or an allowed host
  used as a relay. Tools that ignore the proxy env fail rather than leak.
- A compromised image or base layer. Review what you build and pull.
- Kernel or Docker escapes. The container is a strong boundary, not a hardened VM.

## Credentials

The container home is the host state dir CLAUDE_SAFE_HOME (default
~/.config/claude-safe/home), outside the mounted project.

Only the tokens you pass into the container enter it, plus `PIPELINE_CLAUDE_TOKEN`:
that one is forwarded without a flag (from the environment or the `pipeline-claude-token`
file) unless `--no-secrets` is given. GitHub forwarding also turns on without its flag when
the `forward-gh` marker file exists. Do not mount your home
directory or your SSH keys. Prefer short-lived tokens with the smallest scope that
works. Never commit a token to the repository, to a log or to a report.

## Auto mode

Auto mode lets Claude run tool calls without asking you each time. Inside the
container it still has only what you mounted and passed in. Use it only for work
you would accept without reading each step.

## Reporting a vulnerability

Please do not open a public issue for a security problem. Report it through GitHub
private vulnerability reporting (a GitHub security advisory) on this repository.
That keeps the details private until a fix is ready.

Say what you found, how to reproduce it, and which version you tested. We aim to
acknowledge a report within a few working days, then agree on a fix and a
disclosure date with you.

## Supported versions

Only the latest release on the `master` branch receives security fixes. Older
releases are not patched; upgrade to the latest version.
