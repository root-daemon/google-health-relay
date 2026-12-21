# Security

This relay serves personal health data and has **no authentication**. Treat anything you expose through a public proxy (for example Tailscale Funnel) as public. Prefer `tailscale serve` (tailnet only) unless you want the data public.

- `token.json` holds a Google refresh token. Keep it mode 600 and out of git.
- The server listens on `127.0.0.1` only and answers GET only.

To report a vulnerability, open a [private security advisory](../../security/advisories/new) instead of a public issue.
