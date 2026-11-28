"""Configuration loader with deep defaults so old configs upgrade cleanly across minor versions."""
import copy
import json
import os

DEFAULT_CONFIG = {
    "site_title": "LiteOps",
    "listen_host": "127.0.0.1",
    "listen_port": 18443,
    "base_path": "admin",
    "password_hash": "",
    "secure_cookie": True,
    "allowed_origins": [],
    "db_path": "/var/lib/liteops/ops.db",
    "log_path": "/var/log/liteops/app.log",
    "lock_dir": "/run/liteops",
    "helper_path": "/opt/liteops/liteops/helper.py",
    "modules": {
        "services": True,
        "files": True,
        "web_ssh": True,
        "xui": False,
        "clash_editor": False,
        "warp": False,
    },
    "permissions": {
        "allow_service_restart": True,
        "allow_clash_edit": True,
        "allow_file_browser": True,
        "allow_web_ssh": True,
    },
    "services": [
        {"name": "nginx", "note": "Web / Reverse Proxy"},
        {"name": "fail2ban", "note": "SSH Intrusion Prevention"},
        {"name": "x-ui", "note": "3X-UI Panel", "optional": True},
        {"name": "wireproxy", "note": "Local WARP SOCKS5 Sidecar", "optional": True},
    ],
    "xui": {
        "db_path": "/etc/x-ui/x-ui.db",
        "panel_url": "",
        "sync_script": "",
        "user_aliases": {},
        "sub_urls": {},
        "sub_info_files": {},
        "fallback_totals": {},
        "default_reset_day": 1,
        "abuse_exempt_emails": [],
    },
    "clash_editor": {
        "backup_dir": "/var/lib/liteops/backups/clash",
        "require_ipv6_false": True,
        "profiles": [],
    },
    "warp": {
        "service_name": "wireproxy",
        "proxy_conf": "/etc/wireguard/proxy.conf",
        "socks_addr": "127.0.0.1:40000",
        "watchdog_script": "",
        "watchdog_log": "/var/log/warp-gemini-watchdog.log",
        "probe_gemini": True,
    },
    "security": {
        "cert_path": "",
        "watch_ports": [
            {"port": 22, "proto": "tcp", "role": "OpenSSH", "note": "Remote administration"},
            {"port": 18443, "proto": "tcp", "role": "LiteOps Backend", "note": "Loopback only (127.0.0.1)"},
        ],
        "cron_files": [],
    },
    "files": {
        "bookmarks": [
            {"label": "Web Root /var/www", "path": "/var/www"},
            {"label": "Nginx /etc/nginx", "path": "/etc/nginx"},
            {"label": "Local Scripts /usr/local/bin", "path": "/usr/local/bin"},
            {"label": "Cron Jobs /etc/cron.d", "path": "/etc/cron.d"},
            {"label": "System Logs /var/log", "path": "/var/log"},
            {"label": "Systemd /etc/systemd/system", "path": "/etc/systemd/system"},
            {"label": "LiteOps /opt/liteops", "path": "/opt/liteops"},
            {"label": "Root /", "path": "/"},
        ]
    },
    "thresholds": {
        "min_mem_avail_mb": 120,
        "max_disk_pct": 85,
        "max_swap_pct": 60,
        "max_load1": 2.0,
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path: str) -> dict:
    if not path or not os.path.exists(path):
        return copy.deepcopy(DEFAULT_CONFIG)
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return _deep_merge(DEFAULT_CONFIG, raw)
