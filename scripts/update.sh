#!/usr/bin/env bash
set -euo pipefail

# LiteOps in-place updater (preserves /etc/liteops/config.json and /var/lib/liteops/ops.db)
INSTALL_DIR="/opt/liteops"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

info() { printf "\033[1;34m[LiteOps]\033[0m %s\n" "$*"; }
ok()   { printf "\033[1;32m[  OK   ]\033[0m %s\n" "$*"; }
err()  { printf "\033[1;31m[ ERROR ]\033[0m %s\n" "$*" >&2; exit 1; }

[[ "$(id -u)" -eq 0 ]] || err "Please run as root (sudo bash scripts/update.sh)."
[[ -d "${INSTALL_DIR}" ]] || err "LiteOps does not appear to be installed in ${INSTALL_DIR}."

OLD_VER="$(cat "${INSTALL_DIR}/VERSION" 2>/dev/null || echo unknown)"
NEW_VER="$(cat "${REPO_DIR}/VERSION" 2>/dev/null || echo unknown)"
info "Updating LiteOps: ${OLD_VER} -> ${NEW_VER}"

rm -rf "${INSTALL_DIR}/liteops"
cp -a "${REPO_DIR}/liteops" "${INSTALL_DIR}/liteops"
cp -a "${REPO_DIR}/VERSION" "${INSTALL_DIR}/VERSION"

chown -R root:liteops "${INSTALL_DIR}"
chmod -R g+rX,o-rwx "${INSTALL_DIR}"
chown root:root "${INSTALL_DIR}/liteops/helper.py"
chmod 0755 "${INSTALL_DIR}/liteops/helper.py"

cp "${REPO_DIR}/deploy/liteops.service" /etc/systemd/system/liteops.service
cp "${REPO_DIR}/deploy/liteops-sampler.service" /etc/systemd/system/liteops-sampler.service
cp "${REPO_DIR}/deploy/liteops-sampler.timer" /etc/systemd/system/liteops-sampler.timer

systemctl daemon-reload
systemctl restart liteops.service
systemctl restart liteops-sampler.timer

PORT="$(python3 -c 'import json; print(json.load(open("/etc/liteops/config.json")).get("listen_port", 18443))' 2>/dev/null || echo 18443)"
sleep 1.2
curl -fsS "http://127.0.0.1:${PORT}/api/v1/health" && echo "" && ok "LiteOps updated to v${NEW_VER} successfully."
