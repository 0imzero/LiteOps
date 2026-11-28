# Security Policy

## Supported Versions

| Version | Supported |
| --- | --- |
| 1.x | Yes |

## Security Architecture

LiteOps is designed for single-administrator VPS management and enforces the following boundaries:

1. **Loopback-only binding**: Defaults to `127.0.0.1:18443` and expects TLS termination and rate limiting at Nginx or Caddy.
2. **Least-privilege separation**: The HTTP/WebSocket server runs as non-root user `liteops` (`/usr/sbin/nologin`). Privileged tasks are isolated inside `liteops/helper.py` (`root:root`, mode `0755`), invoked via a single scoped `sudoers` line, reading allowlists exclusively from `/etc/liteops/config.json`.
3. **Authentication & session hardening**:
   - Password stored as salted `scrypt` hash (`N=16384, r=8, p=1`).
   - Session cookie uses `HttpOnly`, `SameSite=Strict`, and `Secure` (in production).
   - Write endpoints require both CSRF header verification (`X-CSRF-Token`) and same-origin check.
   - 5 consecutive failed logins from an IP trigger a 15-minute lockout.
4. **File Explorer restrictions**:
   - Denies reading `/etc/shadow`, `/etc/sudoers`, SSH private keys, TLS private keys, SQLite database files, and `/etc/liteops/config.json`.
   - Automatically redacts lines matching `PrivateKey`, `PresharedKey`, `Password`, `Secret`, `ApiKey`, or `Token`.
5. **Web SSH**: Executes `/usr/bin/ssh` as unprivileged `liteops` so host `sshd` enforces standard authentication (keys/passwords/`fail2ban`). LiteOps never stores SSH credentials on the server; the optional "Remember password" feature stores credentials strictly in the local browser's `localStorage` and can be cleared with one click.

## Reporting a Vulnerability

If you discover a security vulnerability, please **do not** open a public issue.
Instead, use GitHub Private Vulnerability Reporting on this repository (or contact the maintainer privately) with:
- Affected version and OS environment
- Reproduction steps or proof of concept
- Potential impact

We aim to acknowledge reports within 72 hours and ship a patch release (`PATCH` bump) promptly.
