# LiteOps

**English** | [简体中文](./README.md)

[![Version](https://img.shields.io/badge/version-1.3.2-blue.svg)](./CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B%20stdlib-3776AB.svg)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/runtime%20deps-0-brightgreen.svg)](#tech-stack)

A lightweight web ops console for low-memory self-hosted proxy VPSes (1 vCPU / 512 MB – 2 GB RAM) running **3X-UI, Clash subscriptions, and Wireproxy/WARP for Google/Gemini region unlock** — while also working standalone on any general Linux VPS.

Built purely with the Python 3 standard library and vanilla HTML/CSS/JS (zero third-party runtime packages, zero build step, zero external CDNs). Runs at ~20–25 MB RSS under `systemd` cgroup v2 caps and binds strictly to `127.0.0.1`.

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

- **Do I need 3X-UI installed first?**
  - **For full proxy ops** (multi-user IP abuse analytics, Clash YAML editor & rollback, WARP dual-stack Gemini unlock monitoring): install **3X-UI** (and optionally **Wireproxy WARP**) first. `install.sh` auto-detects `/etc/x-ui/x-ui.db` and `/etc/wireguard/proxy.conf`. See [`docs/proxy-setup.md`](./docs/proxy-setup.md) for the complete architecture and config guide.
  - **For general Linux VPS ops**: **No** — disable proxy modules in `config.json` and LiteOps runs as a standalone Linux monitor, file explorer, and Web SSH console.

| Requirement | Details |
| --- | --- |
| OS | Debian 11/12 or Ubuntu 22.04/24.04 (`systemd` + `/proc`) |
| Python | Python 3.10+ (standard library only, no `pip install` needed) |
| Proxy Stack (optional) | 3X-UI / Wireproxy for `xui`, `clash_editor`, and `warp` modules |
| Access / Proxy | SSH tunnel, Caddy, or Nginx (binds to `127.0.0.1:18443`; supports domain or IPv4 IP cert) |
| Optional | `python3-yaml` if enabling strict YAML validation for `clash_editor` |
| Memory Footprint | ~20–25 MB RSS steady-state |

---

## Features

### Proxy Ops Suite (3X-UI + Clash + WARP Unlock)

- **3X-UI Multi-User Traffic & IP Analytics (`xui`)**: Reads `x-ui.db` read-only for per-user usage, quota progress, subscription URLs & offline QR codes, interactive usage donut + stacked time-bucket charts, per-minute GeoIP attribution, and concurrent multi-region IP anomaly detection. Includes [`extras/sync-sub-info.sh`](./extras/sync-sub-info.sh) to sync `Subscription-Userinfo` headers into hosted Clash Nginx profiles.
- **Safe Clash YAML Editor (`clash_editor`)**: Edit hosted `clash.yaml` profiles with SHA256 optimistic locking, YAML syntax & `ipv6: false` validation (preventing client IPv6 leaks), atomic writes (`fsync` + `os.replace`), and 10-version automatic backup & rollback. Includes [`extras/clash.yaml.example`](./extras/clash.yaml.example) and [`extras/nginx-sub.conf.example`](./extras/nginx-sub.conf.example).
- **WARP Dual-Stack Monitor & Gemini Self-Healing (`warp`)**: Many low-cost Japan/APAC VPS IPs get misclassified by Google geolocation as restricted regions (`CHN`/`HKG`), blocking Gemini. Routing AI domains through a local Wireproxy Cloudflare WARP sidecar avoids this (see [`extras/xray-warp-routing.json.example`](./extras/xray-warp-routing.json.example)). LiteOps monitors SOCKS5 latency, IPv4/IPv6 egress, Cloudflare trace colo, and Gemini region eligibility, and ships an opt-in [`extras/warp-gemini-watchdog.py`](./extras/warp-gemini-watchdog.py) self-healing watchdog (disabled by default; rotates WARP endpoints every 5 min when mislocated while preserving dual-stack IPv6).

### Core Linux Modules (Any Linux VPS)

- **Live Telemetry & History**: Direct `/proc` sampling for CPU (including `steal%` and `iowait%`), RAM/Swap, disk/inode, and live network sparklines, plus 30-day rolling SQLite WAL metrics with 24h / 7d trend charts.
- **Service Control**: Monitor configured `systemd` units (state, PID, RSS, uptime), view `journalctl` logs, and run cooldown-protected restarts (`nginx -t` pre-check before reloading Nginx).
- **Read-Only File Explorer**: Three-pane IDE layout (collapsible directory tree, sortable/filterable list, line-numbered preview) with denylists for private keys/shadow/DB files and automatic redaction for `PrivateKey` / `Password` / `Token` lines.
- **Host & Process Inspector**: Hardware, OS/kernel, interfaces, routes, DNS, `sysctl` values, filesystems, installed tool versions, and sortable process table.
- **Built-In Web SSH**: Pure Python stdlib RFC 6455 WebSocket + PTY `/usr/bin/ssh` terminal with theme-aware light/dark palette, optional browser-local password remember (saved only after verified login, never stored on the server), customizable quick commands (add/edit/delete with auto-Enter toggle), `Ctrl+V` / right-click paste, 15-minute idle timeout, and audit logging.
- **Security & Audit**: Expected listening port matrix, SSL cert expiry monitor (aware of 6-day short-lived IP certs), `fail2ban` ban counters, 24h SSH failure count, and full write-action audit log.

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
- **Frontend**: Vanilla HTML/CSS/ES6 JS (~35 KB gzipped total), no bundler, no CDN calls. Includes custom 1:1 native-scale SVG charts (`charts.js`), theme-aware VT100/ANSI emulator (`term.js`), and offline Reed-Solomon SVG QR generator (`qr.js`).
- **Storage**: Single-file SQLite WAL (`/var/lib/liteops/ops.db`) for 30-day rolling metrics, GeoIP cache, IP traffic events, and audit logs.

---

## Quick Install

### 1. Install on your VPS

```bash
# Option 1: with git
git clone https://github.com/0imzero/LiteOps.git
cd LiteOps
sudo bash scripts/install.sh

# Option 2: minimal VPS without git (download release tarball)
mkdir -p LiteOps && curl -fsSL https://github.com/0imzero/LiteOps/archive/refs/tags/v1.3.2.tar.gz | tar -xz --strip-components=1 -C LiteOps
cd LiteOps && sudo bash scripts/install.sh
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
- `scrypt` salted password hash, `HttpOnly + SameSite=Strict + Secure` session cookies (automatically adapted for direct loopback SSH tunnels), CSRF token + Origin check, and 5-attempt per-IP 15-minute lockout.
- Web SSH delegates authentication to host `sshd` without storing SSH credentials.
- Designed for single-admin servers behind an SSH tunnel or HTTPS reverse proxy (no multi-tenant RBAC).

## Versioning & Testing

LiteOps follows [Semantic Versioning 2.0.0](https://semver.org/) (tracked in [`VERSION`](./VERSION) and [`CHANGELOG.md`](./CHANGELOG.md)).

```bash
python3 -m unittest discover -s tests -v
```

## License

[MIT License](./LICENSE)
