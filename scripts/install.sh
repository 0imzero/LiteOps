#!/usr/bin/env bash
set -euo pipefail

# LiteOps interactive installer for Debian / Ubuntu (systemd + Python 3.10+)
INSTALL_DIR="/opt/liteops"
CONF_DIR="/etc/liteops"
DATA_DIR="/var/lib/liteops"
LOG_DIR="/var/log/liteops"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

info()  { printf "\033[1;34m[LiteOps]\033[0m %s\n" "$*"; }
ok()    { printf "\033[1;32m[  OK   ]\033[0m %s\n" "$*"; }
warn()  { printf "\033[1;33m[ WARN  ]\033[0m %s\n" "$*"; }
err()   { printf "\033[1;31m[ ERROR ]\033[0m %s\n" "$*" >&2; exit 1; }

[[ "$(id -u)" -eq 0 ]] || err "Please run as root (sudo bash scripts/install.sh)."
command -v systemctl >/dev/null 2>&1 || err "systemd is required."
command -v python3 >/dev/null 2>&1 || err "Python 3.10+ is required."

PY_OK="$(python3 -c 'import sys; print(1 if sys.version_info >= (3, 10) else 0)')"
[[ "${PY_OK}" == "1" ]] || err "Python 3.10+ is required (found: $(python3 --version))."

# Ensure /etc/hosts resolves local hostname so sudo never stalls on DNS lookup
HOST_NAME="$(hostname)"
if ! grep -qE "(^|[[:space:]])${HOST_NAME}([[:space:]]|$)" /etc/hosts 2>/dev/null; then
  info "Adding '127.0.1.1 ${HOST_NAME}' to /etc/hosts to prevent sudo DNS stalls..."
  printf "127.0.1.1 %s\n" "${HOST_NAME}" >> /etc/hosts
fi

# Auto-detect installed services
HAS_XUI="false"
[[ -f /etc/x-ui/x-ui.db ]] && HAS_XUI="true"
HAS_WARP="false"
[[ -f /etc/wireguard/proxy.conf ]] && HAS_WARP="true"

info "Detected environment:"
echo "  - Python:    $(python3 --version)"
echo "  - 3X-UI DB:  ${HAS_XUI}"
echo "  - Wireproxy: ${HAS_WARP}"
echo ""

BASE_PATH="${LITEOPS_BASE_PATH:-}"
if [[ -z "${BASE_PATH}" ]]; then
  read -r -p "Reverse proxy sub-path (default: admin): " BASE_PATH
  BASE_PATH="${BASE_PATH:-admin}"
fi
BASE_PATH="${BASE_PATH#/}"
BASE_PATH="${BASE_PATH%/}"

LISTEN_PORT="${LITEOPS_PORT:-}"
if [[ -z "${LISTEN_PORT}" ]]; then
  read -r -p "Local loopback listen port (default: 18443): " LISTEN_PORT
  LISTEN_PORT="${LISTEN_PORT:-18443}"
fi

ENABLE_XUI="${LITEOPS_ENABLE_XUI:-${HAS_XUI}}"
if [[ -z "${LITEOPS_ENABLE_XUI:-}" && "${HAS_XUI}" == "true" ]]; then
  read -r -p "Enable optional 3X-UI traffic & IP module? [Y/n]: " ans
  [[ "${ans:-Y}" =~ ^[Nn]$ ]] && ENABLE_XUI="false" || ENABLE_XUI="true"
fi

ENABLE_WARP="${LITEOPS_ENABLE_WARP:-${HAS_WARP}}"
if [[ -z "${LITEOPS_ENABLE_WARP:-}" && "${HAS_WARP}" == "true" ]]; then
  read -r -p "Enable optional Wireproxy/WARP monitor module? [Y/n]: " ans
  [[ "${ans:-Y}" =~ ^[Nn]$ ]] && ENABLE_WARP="false" || ENABLE_WARP="true"
fi

INSTALL_WARP_WATCHDOG="${LITEOPS_INSTALL_WARP_WATCHDOG:-false}"
if [[ -z "${LITEOPS_INSTALL_WARP_WATCHDOG:-}" && "${ENABLE_WARP}" == "true" ]]; then
  echo "  (Optional: recommended for JP/APAC/broadcast-IP VPSes where Google mislocates IPs to CHN/HKG; skip if you don't use WARP for Gemini.)"
  read -r -p "Install WARP Gemini self-healing watchdog (cron every 5 min)? [y/N]: " ans
  [[ "${ans:-N}" =~ ^[Yy]$ ]] && INSTALL_WARP_WATCHDOG="true" || INSTALL_WARP_WATCHDOG="false"
fi

ADMIN_PASS="${LITEOPS_PASSWORD:-}"
if [[ -z "${ADMIN_PASS}" ]]; then
  while true; do
    read -r -s -p "Set LiteOps admin password (min 8 chars): " p1; echo ""
    [[ "${#p1}" -ge 8 ]] || { warn "Password must be at least 8 characters."; continue; }
    read -r -s -p "Confirm admin password: " p2; echo ""
    [[ "${p1}" == "${p2}" ]] || { warn "Passwords do not match."; continue; }
    ADMIN_PASS="${p1}"
    break
  done
fi

info "Creating system user and directories..."
id -u liteops >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin liteops
mkdir -p "${INSTALL_DIR}" "${CONF_DIR}" "${DATA_DIR}/backups/clash" "${LOG_DIR}"

info "Installing LiteOps files into ${INSTALL_DIR}..."
rm -rf "${INSTALL_DIR}/liteops"
cp -a "${REPO_DIR}/liteops" "${INSTALL_DIR}/liteops"
cp -a "${REPO_DIR}/VERSION" "${INSTALL_DIR}/VERSION"

# Lock permissions: app readable by liteops, helper strictly root:root 0755
chown -R root:liteops "${INSTALL_DIR}"
chmod -R g+rX,o-rwx "${INSTALL_DIR}"
chown root:root "${INSTALL_DIR}/liteops/helper.py"
chmod 0755 "${INSTALL_DIR}/liteops/helper.py"

chown -R liteops:liteops "${DATA_DIR}" "${LOG_DIR}"
chmod 0750 "${DATA_DIR}" "${LOG_DIR}"

# Optionally install WARP Gemini self-healing watchdog companion
WATCHDOG_PATH=""
if [[ "${INSTALL_WARP_WATCHDOG}" == "true" ]]; then
  if [[ -f /usr/local/bin/warp-gemini-watchdog.py ]]; then
    warn "/usr/local/bin/warp-gemini-watchdog.py already exists; preserving existing script."
  else
    info "Installing WARP Gemini self-healing watchdog to /usr/local/bin/warp-gemini-watchdog.py..."
    cp "${REPO_DIR}/extras/warp-gemini-watchdog.py" /usr/local/bin/warp-gemini-watchdog.py
    chown root:root /usr/local/bin/warp-gemini-watchdog.py
    chmod 0755 /usr/local/bin/warp-gemini-watchdog.py
  fi
  if [[ ! -f /etc/cron.d/warp-gemini-watchdog ]]; then
    cp "${REPO_DIR}/extras/cron-warp-gemini-watchdog" /etc/cron.d/warp-gemini-watchdog
    chown root:root /etc/cron.d/warp-gemini-watchdog
    chmod 0644 /etc/cron.d/warp-gemini-watchdog
  fi
  WATCHDOG_PATH="/usr/local/bin/warp-gemini-watchdog.py"
elif [[ "${ENABLE_WARP}" == "true" && -f /usr/local/bin/warp-gemini-watchdog.py ]]; then
  WATCHDOG_PATH="/usr/local/bin/warp-gemini-watchdog.py"
fi

# Generate config.json if not already present
if [[ -f "${CONF_DIR}/config.json" ]]; then
  warn "${CONF_DIR}/config.json already exists; preserving existing configuration."
else
  info "Generating ${CONF_DIR}/config.json with scrypt password hash..."
  PWD_HASH="$(LITEOPS_RAW_PASS="${ADMIN_PASS}" PYTHONPATH="${INSTALL_DIR}" python3 -c 'import os; from liteops.auth import hash_password; print(hash_password(os.environ["LITEOPS_RAW_PASS"]))')"
  python3 - "${CONF_DIR}/config.json" "${BASE_PATH}" "${LISTEN_PORT}" "${PWD_HASH}" "${ENABLE_XUI}" "${ENABLE_WARP}" "${WATCHDOG_PATH}" <<'PY'
import json, sys
out_path, base_path, port, pwd_hash, en_xui, en_warp, watchdog_path = sys.argv[1:]
cfg = {
    "site_title": "LiteOps",
    "listen_host": "127.0.0.1",
    "listen_port": int(port),
    "base_path": base_path,
    "password_hash": pwd_hash,
    "secure_cookie": True,
    "db_path": "/var/lib/liteops/ops.db",
    "log_path": "/var/log/liteops/app.log",
    "lock_dir": "/run/liteops",
    "helper_path": "/opt/liteops/liteops/helper.py",
    "modules": {
        "services": True,
        "files": True,
        "web_ssh": True,
        "xui": en_xui == "true",
        "clash_editor": False,
        "warp": en_warp == "true",
    },
    "permissions": {
        "allow_service_restart": True,
        "allow_clash_edit": True,
        "allow_file_browser": True,
        "allow_web_ssh": True,
    },
}
if watchdog_path:
    cfg["warp"] = {
        "watchdog_script": watchdog_path,
        "watchdog_log": "/var/log/warp-gemini-watchdog.log",
    }
    cfg["security"] = {
        "cron_files": [
            {
                "name": "warp-gemini-watchdog",
                "path": "/etc/cron.d/warp-gemini-watchdog",
                "desc": "WARP Gemini region self-healing watchdog (every 5 min)",
            }
        ]
    }
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2, ensure_ascii=False)
    f.write("\n")
PY
  chown root:liteops "${CONF_DIR}/config.json"
  chmod 0640 "${CONF_DIR}/config.json"
fi

info "Installing scoped sudoers rule..."
cp "${REPO_DIR}/deploy/sudoers-liteops" /etc/sudoers.d/liteops
chown root:root /etc/sudoers.d/liteops
chmod 0440 /etc/sudoers.d/liteops
visudo -cf /etc/sudoers.d/liteops >/dev/null || err "sudoers syntax validation failed!"

info "Installing systemd units and logrotate config..."
cp "${REPO_DIR}/deploy/liteops.service" /etc/systemd/system/liteops.service
cp "${REPO_DIR}/deploy/liteops-sampler.service" /etc/systemd/system/liteops-sampler.service
cp "${REPO_DIR}/deploy/liteops-sampler.timer" /etc/systemd/system/liteops-sampler.timer
cp "${REPO_DIR}/deploy/logrotate-liteops" /etc/logrotate.d/liteops

systemctl daemon-reload
systemctl enable --now liteops.service liteops-sampler.timer

sleep 1.2
if curl -fsS "http://127.0.0.1:${LISTEN_PORT}/api/v1/health" >/dev/null 2>&1; then
  ok "LiteOps is running on http://127.0.0.1:${LISTEN_PORT}/"
else
  warn "Health check did not respond yet. Inspect with: journalctl -u liteops -n 40"
fi

SERVER_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
SERVER_IP="${SERVER_IP:-<YOUR_SERVER_IP>}"

cat <<EOF

====================================================================
 LiteOps installed successfully!
====================================================================
 Service: http://127.0.0.1:${LISTEN_PORT}/ (loopback only)

 Choose how to access the console:

 [Option A — Instant Access via SSH Tunnel (no domain or proxy needed)]
   Run this on your local machine:
     ssh -N -L ${LISTEN_PORT}:127.0.0.1:${LISTEN_PORT} root@${SERVER_IP}
   Then open in your browser:
     http://127.0.0.1:${LISTEN_PORT}/

 [Option B — Dedicated Domain with Caddy (automatic HTTPS)]
   See ${REPO_DIR}/deploy/caddy.example -> https://<your-domain>/${BASE_PATH}/

 [Option C — Existing Nginx HTTPS (domain or IPv4 IP certificate)]
   1) cp ${REPO_DIR}/deploy/nginx-rate-limit.conf.example /etc/nginx/conf.d/00-liteops-rate-limit.conf
   2) Include ${REPO_DIR}/deploy/nginx-location.conf.example in your HTTPS server {} block
   3) nginx -t && systemctl reload nginx
   Then open: https://<domain-or-ip>/${BASE_PATH}/

 Config file: ${CONF_DIR}/config.json
 Logs:        journalctl -u liteops -f
====================================================================
EOF
