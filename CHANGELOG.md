# Changelog

All notable changes to LiteOps will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
  - `--demo` local preview mode with RFC 5737 synthetic data and interactive demo shell.
  - Interactive `scripts/install.sh`, `scripts/update.sh`, `scripts/uninstall.sh`, and `scripts/privacy_check.py`.
  - Production-tested `systemd` cgroup v2 units, scoped `sudoers`, `logrotate`, Nginx, and Caddy templates.
  - Unit and end-to-end test suite (`tests/test_liteops.py`).
