# LiteOps

**English** | [简体中文](./README.md)

[![Version](https://img.shields.io/badge/version-1.0.1-blue.svg)](./CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B%20stdlib-3776AB.svg)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/runtime%20deps-0-brightgreen.svg)](#tech-stack)

A lightweight web ops console built for low-memory Linux VPSes (1 vCPU / 512 MB – 2 GB RAM).

The backend uses only the Python 3 standard library, and the frontend is plain HTML/CSS/JS with zero build step and zero external CDN requests. It runs at ~25 MB RSS under strict `systemd` cgroup v2 memory caps and binds strictly to `127.0.0.1` behind your existing Nginx or Caddy HTTPS reverse proxy.

> Preview the UI locally with built-in demo data (works on Linux, macOS, and Windows):
> ```bash
> git clone https://github.com/0imzero/LiteOps.git
> cd LiteOps
> python3 -m liteops.server --demo
> # Open http://127.0.0.1:18443/  (demo password: demo)
> ```

![LiteOps Overview Dark](./docs/screenshots/overview-dark.png)

---

## Requirements

| Requirement | Details |
| --- | --- |
| OS | Debian 11/12 or Ubuntu 22.04/24.04 (`systemd` + `/proc`) |
| Python | Python 3.10+ (standard library only, no `pip install` needed) |
| Access / Proxy | SSH tunnel, Caddy, or Nginx | Binds to `127.0.0.1:18443`; access over an SSH tunnel or an HTTPS reverse proxy (domain or IP cert) |
| Optional | `python3-yaml` if enabling strict YAML validation for `clash_editor` |
| Memory Footprint | ~25 MB RSS steady-state |

---

## Features

LiteOps splits functionality into **core Linux modules** and **optional modules** toggled in `/etc/liteops/config.json`. Disabled modules are hidden in the UI and return `404` on the API.

### Core Modules (Any Linux VPS)

- **Live Telemetry & History**: Zero-dependency `/proc` sampling for CPU (including `steal%` and `iowait%`), RAM/Swap, disk/inode, and live network sparklines. A `systemd` timer stores 30-day rolling metrics in SQLite WAL for interactive 24h / 7d trend charts.
- **Service Control**: Monitor configured `systemd` units (state, PID, RSS, uptime), view `journalctl` logs, and run cooldown-protected restarts (runs `nginx -t` before reloading Nginx).
- **Read-Only File Explorer**: Three-pane IDE layout (collapsible directory tree, sortable/filterable list, line-numbered preview) with hard denylists for private keys/shadow/DB files and automatic line redaction for `PrivateKey` / `Password` / `Token` fields.
- **Host & Process Inspector**: Hardware, OS/kernel, interfaces, routes, DNS, `sysctl` values, filesystems, installed tool versions, and sortable process table.
- **Built-In Web SSH**: Pure Python stdlib RFC 6455 WebSocket + PTY `/usr/bin/ssh` terminal with `Ctrl+V` / right-click paste, quick command bar, 15-minute idle timeout, and audit logging.
- **Security & Audit**: Expected listening port matrix, SSL cert expiry monitor (aware of 6-day short-lived IP certs), `fail2ban` ban counters, 24h SSH failure count, and full write-action audit log.
- **UI Ergonomics**: Bottom-left preferences popover with Dark / Light / System theme, configurable polling (`3s` / `5s` / `10s` / pause), IP masking toggle, and mobile navigation bar.

### Optional Modules

- **`xui` (3X-UI Read-Only Traffic & IP Analytics)**: Reads `x-ui.db` read-only for multi-account usage, quota bars, subscription QR codes, interactive usage donut + stacked time-bucket charts, per-minute GeoIP attribution, and multi-region concurrent-IP anomaly detection.
- **`clash_editor` (Safe Clash YAML Editor)**: Whitelisted YAML editor with SHA256 optimistic locking, syntax/structure validation, atomic writes (`fsync` + `os.replace`), and 10-version automatic backup & rollback.
- **`warp` (Wireproxy / WARP Monitor)**: Checks local SOCKS5 latency, dual-stack IPv4/IPv6 egress, Cloudflare trace colo, and optional region unlock status with watchdog log viewer.

---

## Screenshots

| Usage Breakdown, Stacked Bars & IP Tracking | Read-Only File Explorer with Secret Redaction |
| :---: | :---: |
| ![Users Analytics](./docs/screenshots/users-analytics.png) | ![Files IDE](./docs/screenshots/files-ide.png) |

| Pure-Stdlib WebSocket PTY SSH | Light Theme & Preferences Popover |
| :---: | :---: |
| ![Web SSH](./docs/screenshots/web-ssh.png) | ![Overview Light](./docs/screenshots/overview-light.png) |

---

## Tech Stack

- **Backend**: Pure Python 3 stdlib (`ThreadingHTTPServer`, `sqlite3` WAL, `hashlib.scrypt`, `pty`/`termios`, `select`, `gzip`) with zero pip dependencies. Reads `/proc` directly with a single batched `systemctl show` call, capped via `systemd` cgroup v2 (`MemoryHigh=110M`, `MemoryMax=140M`, `MemorySwapMax=0`).
- **Frontend**: Vanilla HTML/CSS/ES6 JS (~35 KB gzipped total), no bundler, no CDN calls. Includes custom 1:1 native-scale SVG charts (`charts.js`), VT100/ANSI emulator (`term.js`), and offline Reed-Solomon SVG QR generator (`qr.js`).
- **Storage**: Single-file SQLite WAL (`/var/lib/liteops/ops.db`) for 30-day rolling metrics, GeoIP cache, IP traffic events, and audit logs.

---

## Quick Install

### 1. Install on your VPS

```bash
git clone https://github.com/0imzero/LiteOps.git
cd LiteOps
sudo bash scripts/install.sh
```

### 2. Access the Console (choose one)

LiteOps listens on `127.0.0.1:18443` by default:

- **Option A — SSH Tunnel (instant, no domain or reverse proxy needed)**:
  ```bash
  # Run on your local machine
  ssh -N -L 18443:127.0.0.1:18443 root@<your-server-ip>
  # Open http://127.0.0.1:18443/
  ```
- **Option B — Dedicated Domain with Caddy (automatic HTTPS)**:
  See [`deploy/caddy.example`](./deploy/caddy.example) and open `https://<your-domain>/admin/`.
- **Option C — Existing Nginx HTTPS (domain or IPv4 IP certificate)**:
  Copy [`deploy/nginx-rate-limit.conf.example`](./deploy/nginx-rate-limit.conf.example) to `/etc/nginx/conf.d/00-liteops-rate-limit.conf`, include [`deploy/nginx-location.conf.example`](./deploy/nginx-location.conf.example) inside your HTTPS `server {}` block, reload Nginx, and open `https://<domain-or-ip>:<port>/admin/`.

## Update & Uninstall

```bash
# Update in place (preserves /etc/liteops/config.json and /var/lib/liteops/ops.db)
cd LiteOps && git pull && sudo bash scripts/update.sh

# Uninstall (removes LiteOps files and units only; remove reverse-proxy blocks manually)
sudo bash scripts/uninstall.sh
```

## Security Model

See [`SECURITY.md`](./SECURITY.md) for full details:
- Runs as unprivileged user `liteops`; privileged tasks go through `root:root 0755` `liteops/helper.py` with fixed subcommands and config-driven allowlists.
- `scrypt` salted password hash, `HttpOnly + SameSite=Strict + Secure` session cookies, CSRF token + Origin check, and 5-attempt per-IP 15-minute lockout.
- Web SSH delegates authentication to host `sshd` without storing SSH credentials.
- Designed for single-admin servers behind an HTTPS reverse proxy (no multi-tenant RBAC).

## Versioning & Testing

LiteOps follows [Semantic Versioning 2.0.0](https://semver.org/) (tracked in [`VERSION`](./VERSION) and [`CHANGELOG.md`](./CHANGELOG.md)).

```bash
python3 -m unittest discover -s tests -v
```

## License

[MIT License](./LICENSE)
