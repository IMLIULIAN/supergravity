# Security Policy

## Security & Privacy Design Principles

1. **Local-Only Session Isolation**: Browser profiles, cookies, logs, lock files, and downloaded outputs stay strictly on the user's local machine (under `~/.supergravity/` by default). Supergravity never phones home or transmits session credentials to third-party servers.
2. **No Anti-Bot or CAPTCHA Bypass**: Supergravity explicitly refuses to automate Google login forms, 2FA challenges, onboarding consents, or CAPTCHAs (`reCAPTCHA`, `Turnstile`, `hCaptcha`). When any blocker is detected, providers immediately return `auth_required`, `onboarding_required`, or `captcha_blocked` and instruct the user to interact directly via `supergravity login`.
3. **Credit & Compute Safety**:
   - Credit-consuming web actions default to `submit=False` (dry-run) and use exclusive PID lock files to prevent concurrent double-submission.
   - Colab Pro+ runs auto-terminate temporary sessions when `keep_alive=False`, and `colab_disconnect_all` provides explicit cloud runtime termination.
4. **Loopback-Only CDP**: Chrome remote debugging binds to `127.0.0.1` by default. Never expose CDP ports (`--host 0.0.0.0`) on untrusted networks.

## Reporting a Vulnerability

If you discover a security vulnerability (for example, credential leakage, command injection in CLI/MCP arguments, or unsafe lock/temp file handling):

- **Do not** open a public GitHub issue containing exploit details or credentials.
- Use GitHub's **Private Vulnerability Reporting** ("Security" tab → "Report a vulnerability") on the repository, or contact the maintainer privately with steps to reproduce and affected versions.

We aim to acknowledge reports within 72 hours and ship fixes promptly.
