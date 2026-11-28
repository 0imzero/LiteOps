#!/usr/bin/env bash
# LiteOps Companion: 3X-UI Subscription-Userinfo Header Sync
# Fetches `Subscription-Userinfo` headers from native 3X-UI subscription URLs
# and writes Nginx `add_header` snippets so custom hosted Clash YAML profiles
# continue to display accurate upload/download/quota/expire info in Clash clients.
#
# Config file format (/etc/liteops/sub-sync.conf):
#   SUB_URL|NGINX_INC_FILE|FALLBACK_TOTAL_BYTES
#
# Example:
#   https://ops.example.com:2096/sub/alice_token|/etc/nginx/conf.d/sub_info_alice.inc|536870912000
set -euo pipefail

CONF_FILE="${1:-${SUB_SYNC_CONF:-/etc/liteops/sub-sync.conf}}"
CHANGED=0

if [[ ! -f "${CONF_FILE}" ]]; then
  echo "Config not found: ${CONF_FILE}" >&2
  exit 1
fi

sync_one() {
  local sub_url="$1"
  local inc_file="$2"
  local fallback_total="${3:-}"
  local info new_conf old_conf

  info="$(curl -skI --max-time 10 "${sub_url}" | grep -i "^subscription-userinfo:" | tr -d '\r' | sed 's/^[^:]*:[[:space:]]*//' || true)"
  if [[ -n "${info}" ]]; then
    if [[ -n "${fallback_total}" ]]; then
      info="$(printf '%s' "${info}" | sed "s/total=0;/total=${fallback_total};/")"
    fi
    new_conf="add_header Subscription-Userinfo \"${info}\" always;"
    old_conf="$(cat "${inc_file}" 2>/dev/null || true)"
    if [[ "${new_conf}" != "${old_conf}" ]]; then
      printf '%s\n' "${new_conf}" > "${inc_file}"
      CHANGED=1
    fi
  fi
}

while IFS='|' read -r sub_url inc_file fallback_total; do
  # Skip blank lines and comments
  [[ -z "${sub_url// }" || "${sub_url}" =~ ^[[:space:]]*# ]] && continue
  sync_one "${sub_url}" "${inc_file}" "${fallback_total:-}"
done < "${CONF_FILE}"

if [[ "${CHANGED}" -eq 1 ]]; then
  nginx -t && systemctl reload nginx
fi
