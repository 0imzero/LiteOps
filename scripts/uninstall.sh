#!/usr/bin/env bash
set -euo pipefail

# LiteOps clean uninstaller (does NOT touch nginx, caddy, x-ui, or wireproxy)
info() { printf "\033[1;34m[LiteOps]\033[0m %s\n" "$*"; }
ok()   { printf "\033[1;32m[  OK   ]\033[0m %s\n" "$*"; }
err()  { printf "\033[1;31m[ ERROR ]\033[0m %s\n" "$*" >&2; exit 1; }

[[ "$(id -u)" -eq 0 ]] || err "Please run as root (sudo bash scripts/uninstall.sh)."

info "Stopping and disabling LiteOps services..."
systemctl disable --now liteops.service liteops-sampler.timer 2>/dev/null || true
rm -f /etc/systemd/system/liteops.service /etc/systemd/system/liteops-sampler.service /etc/systemd/system/liteops-sampler.timer
systemctl daemon-reload

info "Removing sudoers, logrotate, and application files..."
rm -f /etc/sudoers.d/liteops /etc/logrotate.d/liteops
rm -rf /opt/liteops

read -r -p "Also delete config (/etc/liteops) and database/logs (/var/lib/liteops, /var/log/liteops)? [y/N]: " ans
if [[ "${ans:-N}" =~ ^[Yy]$ ]]; then
  rm -rf /etc/liteops /var/lib/liteops /var/log/liteops
  userdel liteops 2>/dev/null || true
  ok "Removed config, database, logs, and liteops user."
else
  info "Preserved /etc/liteops and /var/lib/liteops."
fi

ok "LiteOps uninstalled cleanly. Remember to remove the reverse-proxy location block from Nginx/Caddy if added."
