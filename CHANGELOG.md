# Changelog

All notable changes to LiteOps will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.4.0] - 2026-11-29

### Added
- **Account Abuse Alert Acknowledge & Exemption (`POST /api/v1/users/abuse-ack`)**:
  - Added persistent SQLite `abuse_acks` storage (plus optional `xui.abuse_exempt_emails` in `config.json`) so verified false positives caused by switching between mobile hotspot, campus/office Wi-Fi, or carrier NAT can be dismissed without losing IP traffic visibility.
  - Added inline **「已核实 (24h 忽略)」** and **「豁免此账号」** quick actions directly on the global top alert banner and on each risk card under `用户流量 → IP 与异常记录`.
  - Suppressed accounts immediately clear the global red alert banner and sidebar risk pill while keeping 24h IP/region stats visible and offering a one-click **「恢复检测」** action (also supports pre-exempting trusted accounts and live interaction in `--demo` mode).

## [1.3.2] - 2026-11-28

### Fixed
- **Global Typography & Windows CJK Font Consistency**:
  - Removed `ui-monospace` from `--font-mono` and SVG chart labels in `charts.js`, fixing the Chrome/Edge on Chinese Windows issue where `ui-monospace` fell back to jagged serif `NSimSun` (新宋体) on numbers, pills, and mixed Chinese text.
  - Updated `--font-mono` to `"Cascadia Mono", "JetBrains Mono", "SFMono-Regular", Consolas, Menlo, Monaco, "PingFang SC", "Microsoft YaHei UI", "Microsoft YaHei", monospace` so code, logs, and terminal output use crisp sans-mono with clean CJK fallback.
  - Standardized UI chrome, KPI cards, sidebar pills, file bookmark chips, system info cards, service/process/user/security tables, and chart labels onto `--font-sans` with `font-variant-numeric: tabular-nums` (`.tnum`), reserving `.mono` strictly for code, logs, paths, commands, URLs, and terminal screens.

## [1.3.1] - 2026-11-28

### Fixed
- Widened the button-name input column in the Web SSH custom quick-command modal (and stacked inputs on narrow screens) so the placeholder and labels no longer clip.

### Changed
- Linked the version footer (`LiteOps vX.Y.Z`) inside the Preferences popover to the official GitHub repository with a GitHub mark icon.

## [1.3.0] - 2026-11-28

### Added
- **WARP Gemini Self-Healing Watchdog (`extras/warp-gemini-watchdog.py` + `extras/cron-warp-gemini-watchdog`)**:
  - Configurable, pure-stdlib Python watchdog that probes Gemini region eligibility through local Wireproxy every 5 minutes and automatically rotates Cloudflare WARP WireGuard endpoints whenever mislocated (e.g. `CHN`/`HKG`) or unreachable.
  - Preserves dual-stack IPv6 lines in `proxy.conf`, guards against overlapping runs with `flock`, auto-trims logs, supports `--dry-run` / CLI & env overrides, and restores the original config if all candidates fail.
  - Integrated as an **opt-in** prompt (default `N`) in `scripts/install.sh` only when `/etc/wireguard/proxy.conf` is detected — zero overhead on general Linux VPSes or nodes that do not need WARP.
- **3X-UI Subscription Traffic Header Sync (`extras/sync-sub-info.sh` + `extras/sub-sync.conf.example` + `extras/cron-sync-sub-info`)**:
  - Config-driven Bash companion that syncs `Subscription-Userinfo` headers from native 3X-UI subscriptions into Nginx `.inc` snippets every 5 minutes so customized Clash profiles keep showing live quota & reset dates.
- **Proxy Stack Templates**:
  - Added sanitized reference templates for Nginx multi-user Clash hosting (`extras/nginx-sub.conf.example`), 3X-UI/Xray WARP AI domain routing (`extras/xray-warp-routing.json.example`), and a `ipv6: false` Clash profile (`extras/clash.yaml.example`), documented in `docs/proxy-setup.md`.

## [1.2.1] - 2026-11-28

### Fixed
- Hydrate topbar host/uptime/IP and sidebar status badges immediately on initial page load or refresh on any non-overview tab (fixes `--` placeholders appearing in the header after refreshing on sub-pages).
- Keep topbar uptime refreshed periodically while working in non-overview tabs.

## [1.2.0] - 2026-11-28

### Added
- **Customizable Web SSH Quick Commands**:
  - Added a **`+ 自定义`** manager modal in the Web SSH command bar to add, edit, delete, or reset custom quick commands (saved locally in browser `localStorage`).
  - Supports toggling **auto-Enter** per command so template commands can either run immediately or fill the terminal prompt for extra arguments.

## [1.1.0] - 2026-11-28

### Added
- **Web SSH Remember Password (Browser-Local)**:
  - Added an optional password field, a **Remember Password** checkbox, and a one-click **Clear** button in the Web SSH bar.
  - Passwords are saved to browser `localStorage` (keyed by `user@host:port`) **only after SSH authentication succeeds** — never saved on failed logins, never stored on the VPS server, and auto-submitted at most once per connection to prevent accidental lockouts.
  - Works whether the password is entered in the toolbar field or typed/pasted directly inside the terminal prompt.

## [1.0.2] - 2026-11-28

### Fixed
- Made the Web SSH terminal theme-aware: switches cleanly between dark charcoal (`#0c1117`) and light slate (`#f8fafc`) with matched ANSI color palettes when toggling Dark / Light / System theme.
- Restored server primary IP detection (`public_hint`) in `liteops/collectors/system.py` so the topbar IP badge renders in production deployments.

### Added
- Added [`docs/proxy-setup.md`](./docs/proxy-setup.md) detailing the 3X-UI + Clash subscription + Wireproxy WARP dual-stack Google/Gemini unlock architecture and `/etc/liteops/config.json` setup.
- Added a no-git tarball installation command to `README.md` and `README_EN.md` for minimal VPS images.

## [1.0.1] - 2026-11-28

### Fixed
- Automatically adapt session cookie `Path` and `Secure` attributes for direct loopback connections (`127.0.0.1` / `localhost`, e.g. SSH local port forwarding) while keeping strict `Path=/<base_path>/; Secure` behind HTTPS reverse proxies.

### Changed
- Updated `scripts/install.sh` post-install output to print a ready-to-run SSH tunnel command with the detected server IP alongside Caddy and Nginx reverse-proxy options.
- Expanded `deploy/caddy.example` with a complete standalone domain Caddyfile block in addition to the sub-path snippet.
- Clarified the three server access methods (SSH tunnel, Caddy auto-HTTPS, and Nginx with domain or IPv4 IP certificate) in both `README.md` and `README_EN.md`.

## [1.0.0] - 2026-11-28

### Added
- **Core Linux Ops Console** built on Python 3 stdlib and vanilla HTML/CSS/JS (~25 MB RSS, zero runtime dependencies):
  - Live `/proc` system telemetry (CPU with `steal%`/`iowait%`, memory/swap, disk/inode, network sparkline) and 24h/7d SQLite WAL trend charts.
  - Zero-fork `/proc` process scanner and batched `systemctl show` service status, `journalctl` log viewer, and cooldown-protected service restart (`nginx -t` pre-check).
  - Three-pane read-only File Explorer with collapsible directory tree, line-numbered code preview, secret denylist, and automatic credential redaction.
  - Full host/network/sysctl/process inspector.
  - Pure-stdlib RFC 6455 WebSocket + PTY OpenSSH terminal with `TIOCSCTTY`, `Ctrl+V`/right-click paste, quick commands, and clean `1000` close handshake.
  - Security posture panel (listening port matrix, short-lived-cert-aware SSL expiry check, `fail2ban` status, 24h SSH failures) and audit log table.
  - Bottom-left Preferences popover with Dark / Light / System theme, polling interval selector, IP masking toggle, and mobile layout.
- **Optional Pluggable Modules** (`modules` toggles in `config.json`, hidden in UI when disabled):
  - `xui`: Read-only 3X-UI traffic dashboard, usage donut, stacked hourly/daily bars, per-minute GeoIP attribution, and concurrent multi-region IP anomaly detection.
  - `clash_editor`: Whitelisted Clash YAML editor with SHA256 optimistic lock, validation, atomic save, and 10-version backup rollback.
  - `warp`: Wireproxy SOCKS5 dual-stack IPv4/IPv6 egress monitor, region check, and watchdog log viewer.
- **Deployment & Tooling**:
  - `--demo` local preview mode with built-in demo data and interactive demo shell.
  - Interactive `scripts/install.sh`, `scripts/update.sh`, `scripts/uninstall.sh`, and `scripts/privacy_check.py`.
  - Production-tested `systemd` cgroup v2 units, scoped `sudoers`, `logrotate`, Nginx, and Caddy templates.
  - Unit and end-to-end test suite (`tests/test_liteops.py`).
