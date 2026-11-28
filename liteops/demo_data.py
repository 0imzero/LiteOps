"""Synthetic RFC 5737 demo dataset for `python3 -m liteops.server --demo` local preview & screenshots."""
import hashlib
import math
import time

from . import __version__


class DemoProvider:
    def __init__(self):
        self.boot_ts = int(time.time()) - (14 * 86400 + 6 * 3600 + 23 * 60)
        self.abuse_acks: dict[str, dict] = {}
        self.clash_files = {
            "alice": (
                "mixed-port: 7890\n"
                "allow-lan: false\n"
                "mode: rule\n"
                "log-level: info\n"
                "ipv6: false\n\n"
                "proxy-providers:\n"
                "  EdgeNodes:\n"
                "    type: http\n"
                "    url: https://example.com:8443/sub/alice/nodes\n"
                "    interval: 3600\n\n"
                "proxy-groups:\n"
                "  - name: Proxy\n"
                "    type: select\n"
                "    use:\n"
                "      - EdgeNodes\n\n"
                "rules:\n"
                "  - GEOSITE,cn,DIRECT\n"
                "  - GEOIP,CN,DIRECT\n"
                "  - MATCH,Proxy\n"
            ),
            "bob": (
                "mixed-port: 7890\n"
                "mode: rule\n"
                "ipv6: false\n\n"
                "proxy-providers:\n"
                "  EdgeNodes:\n"
                "    type: http\n"
                "    url: https://example.com:8443/sub/bob/nodes\n"
                "    interval: 3600\n\n"
                "proxy-groups:\n"
                "  - name: Proxy\n"
                "    type: select\n"
                "    use:\n"
                "      - EdgeNodes\n\n"
                "rules:\n"
                "  - GEOSITE,cn,DIRECT\n"
                "  - MATCH,Proxy\n"
            ),
        }
        self.fs_dirs = {
            "/": [
                ("etc", "dir", 0, "755"),
                ("opt", "dir", 0, "755"),
                ("var", "dir", 0, "755"),
                ("usr", "dir", 0, "755"),
            ],
            "/etc": [
                ("nginx", "dir", 0, "755"),
                ("wireguard", "dir", 0, "755"),
                ("cron.d", "dir", 0, "755"),
                ("liteops", "dir", 0, "750"),
                ("shadow", "file", 1042, "640"),
            ],
            "/etc/nginx": [
                ("conf.d", "dir", 0, "755"),
                ("snippets", "dir", 0, "755"),
                ("nginx.conf", "file", 1447, "644"),
            ],
            "/etc/nginx/conf.d": [
                ("sub.conf", "file", 982, "644"),
                ("00-liteops-rate-limit.conf", "file", 74, "644"),
            ],
            "/etc/nginx/snippets": [
                ("liteops-location.conf", "file", 1120, "644"),
            ],
            "/etc/wireguard": [
                ("proxy.conf", "file", 1420, "600"),
                ("proxy.conf.bak", "file", 1420, "600"),
            ],
            "/etc/cron.d": [
                ("sync-sub-info", "file", 68, "644"),
                ("warp-watchdog", "file", 112, "644"),
            ],
            "/var": [("www", "dir", 0, "755"), ("log", "dir", 0, "755")],
            "/var/www": [("sub", "dir", 0, "755")],
            "/var/www/sub": [
                ("alice", "dir", 0, "755"),
                ("bob", "dir", 0, "755"),
            ],
            "/var/www/sub/alice": [("clash.yaml", "file", 5420, "644")],
            "/var/www/sub/bob": [("clash.yaml", "file", 4890, "644")],
            "/var/log": [
                ("warp-gemini-watchdog.log", "file", 4820, "644"),
                ("liteops", "dir", 0, "750"),
            ],
            "/opt": [("liteops", "dir", 0, "750")],
            "/opt/liteops": [
                ("liteops", "dir", 0, "750"),
                ("VERSION", "file", 6, "644"),
            ],
            "/usr": [("local", "dir", 0, "755")],
            "/usr/local": [("bin", "dir", 0, "755")],
            "/usr/local/bin": [
                ("sync-sub-info.sh", "file", 820, "755"),
                ("warp-gemini-watchdog.py", "file", 3920, "755"),
            ],
        }
        self.fs_files = {
            "/etc/nginx/conf.d/sub.conf": (
                "server {\n"
                "    listen 8443 ssl;\n"
                "    server_name demo-vps-01.example.com;\n"
                "    ssl_certificate /etc/ssl/certs/demo-fullchain.pem;\n"
                "    ssl_certificate_key /etc/ssl/private/demo-privkey.pem;\n\n"
                "    include /etc/nginx/snippets/liteops-location.conf;\n"
                "}\n"
            ),
            "/etc/wireguard/proxy.conf": (
                "[Interface]\n"
                "PrivateKey = [REDACTED_BY_SECURITY_POLICY]\n"
                "Address = 172.16.0.2/32, 2001:db8:4700::2/128\n"
                "MTU = 1420\n\n"
                "[Peer]\n"
                "PublicKey = [REDACTED_BY_SECURITY_POLICY]\n"
                "Endpoint = 162.159.192.5:2408\n\n"
                "[Socks5]\n"
                "BindAddress = 127.0.0.1:40000\n"
            ),
            "/var/www/sub/alice/clash.yaml": self.clash_files["alice"],
            "/var/www/sub/bob/clash.yaml": self.clash_files["bob"],
            "/etc/cron.d/sync-sub-info": "*/5 * * * * root /usr/local/bin/sync-sub-info.sh >/dev/null 2>&1\n",
            "/opt/liteops/VERSION": f"{__version__}\n",
        }

    def live_metrics(self) -> dict:
        now = int(time.time())
        wave = math.sin(now / 7.0)
        cpu = round(14.5 + 4.2 * wave, 1)
        return {
            "ts": now,
            "hostname": "demo-vps-01",
            "public_hint": "203.0.113.10",
            "uptime_sec": now - self.boot_ts,
            "bbr": "bbr",
            "cpu": {"total_pct": cpu, "user_pct": round(cpu * 0.72, 1), "sys_pct": round(cpu * 0.22, 1), "iowait_pct": 0.4, "steal_pct": 0.3},
            "load": [0.19, 0.24, 0.21],
            "memory": {"total_mb": 967.5, "used_mb": 318.4, "available_mb": 649.1, "free_mb": 182.0, "buff_cache_mb": 467.1, "used_pct": 32.9, "swap_total_mb": 512.0, "swap_used_mb": 8.0, "swap_pct": 1.6},
            "disk": {"mount": "/", "total_gb": 15.0, "used_gb": 2.4, "free_gb": 12.6, "used_pct": 16.0, "inode_pct": 4.1},
            "network": {"iface": "eth0", "rx_bps": round(1850000 + 420000 * wave, 1), "tx_bps": round(460000 + 95000 * wave, 1), "rx_total_gb": 48.62, "tx_total_gb": 19.34},
            "alerts": [],
        }

    def history(self, range_key: str = "24h") -> dict:
        now = int(time.time())
        step = 300 if range_key != "7d" else 1800
        count = 96 if range_key != "7d" else 120
        pts = []
        for i in range(count):
            ts = now - (count - 1 - i) * step
            base_cpu = 12.0 + 7.5 * math.sin(i * 0.28) + (28.0 if i in (18, 62) else 0.0)
            mem = 312.0 + 18.0 * math.sin(i * 0.14)
            pts.append(
                {
                    "ts": ts,
                    "cpu_pct": round(max(2.0, base_cpu), 1),
                    "steal_pct": round(0.3 + 0.4 * abs(math.sin(i * 0.5)), 1),
                    "mem_used_mb": round(mem, 1),
                    "mem_avail_mb": round(967.5 - mem, 1),
                    "disk_pct": 16.0,
                    "load1": round(0.15 + base_cpu / 100.0, 2),
                    "warp_ok": 1,
                    "gemini_cc": "JPN",
                    "svc_ok_count": 5,
                }
            )
        return {"range": range_key, "sample_count": len(pts), "warp_uptime_pct": 100.0, "gemini_unlock_pct": 99.2, "points": pts}

    def services(self) -> dict:
        up = int(time.time()) - self.boot_ts
        return {
            "ts": int(time.time()),
            "ok_count": 5,
            "total_count": 5,
            "services": [
                {"name": "x-ui", "mode": "systemd", "installed": True, "active": True, "state": "active", "sub_state": "running", "pid": 1420, "rss_mb": 116.4, "uptime_sec": up, "can_restart": True, "note": "3X-UI Panel"},
                {"name": "xray", "mode": "child-of-x-ui", "installed": True, "active": True, "state": "active", "sub_state": "running", "pid": 1438, "rss_mb": 64.2, "uptime_sec": up, "can_restart": True, "restart_target": "x-ui", "note": "Managed child process of x-ui"},
                {"name": "wireproxy", "mode": "systemd", "installed": True, "active": True, "state": "active", "sub_state": "running", "pid": 1592, "rss_mb": 29.8, "uptime_sec": up - 3600, "can_restart": True, "note": "Local WARP SOCKS5 (127.0.0.1:40000)"},
                {"name": "nginx", "mode": "systemd", "installed": True, "active": True, "state": "active", "sub_state": "running", "pid": 912, "rss_mb": 15.6, "uptime_sec": up, "can_restart": True, "note": "2 processes (master + worker)"},
                {"name": "fail2ban", "mode": "systemd", "installed": True, "active": True, "state": "active", "sub_state": "running", "pid": 844, "rss_mb": 26.1, "uptime_sec": up, "can_restart": True, "note": "SSH Intrusion Prevention"},
            ],
        }

    def users(self) -> dict:
        now = int(time.time())
        return {
            "ok": True,
            "ts": now,
            "inbounds": [
                {"id": 1, "remark": "Reality-TCP", "protocol": "vless", "port": 443, "enable": True, "up": 890 * 1024 ** 2, "down": 6420 * 1024 ** 2},
                {"id": 2, "remark": "Hysteria2-UDP", "protocol": "hysteria", "port": 34567, "enable": True, "up": 410 * 1024 ** 2, "down": 11240 * 1024 ** 2},
            ],
            "users": [
                {
                    "email": "alice",
                    "label": "主账号",
                    "enable": True,
                    "upload_bytes": 620 * 1024 ** 2,
                    "download_bytes": 4820 * 1024 ** 2,
                    "used_bytes": 5440 * 1024 ** 2,
                    "total_bytes": 500 * 1024 ** 3,
                    "used_pct": 1.06,
                    "expire_ts": now + 26 * 86400,
                    "days_to_expire": 26,
                    "reset_day": 1,
                    "days_to_reset": 14,
                    "limit_ip": 0,
                    "online_ip_count": 1,
                    "recorded_ip_count": 1,
                    "recent_ips": [{"ip": "198.51.100.42", "ip_masked": "198.51.*.*", "location": "日本·东京", "isp": "Example Fiber", "last_seen": now - 40, "recent": True}],
                    "sub_url": "https://demo-vps-01.example.com:8443/sub/alice/clash.yaml",
                    "sub_url_masked": "https://demo-vps-01.example.com:8443/sub/al****ce/clash.yaml",
                    "header_synced": True,
                },
                {
                    "email": "bob",
                    "label": "朋友节点-1",
                    "enable": True,
                    "upload_bytes": 480 * 1024 ** 2,
                    "download_bytes": 11890 * 1024 ** 2,
                    "used_bytes": 12370 * 1024 ** 2,
                    "total_bytes": 100 * 1024 ** 3,
                    "used_pct": 12.08,
                    "expire_ts": now + 26 * 86400,
                    "days_to_expire": 26,
                    "reset_day": 1,
                    "days_to_reset": 14,
                    "limit_ip": 5,
                    "online_ip_count": 2,
                    "recorded_ip_count": 2,
                    "recent_ips": [
                        {"ip": "203.0.113.88", "ip_masked": "203.0.*.*", "location": "中国·上海", "isp": "Example Telecom", "last_seen": now - 25, "recent": True},
                        {"ip": "192.0.2.15", "ip_masked": "192.0.*.*", "location": "中国·广东·深圳", "isp": "Example Mobile", "last_seen": now - 95, "recent": True},
                    ],
                    "sub_url": "https://demo-vps-01.example.com:8443/sub/bob/clash.yaml",
                    "sub_url_masked": "https://demo-vps-01.example.com:8443/sub/bo****ob/clash.yaml",
                    "header_synced": True,
                },
                {
                    "email": "charlie",
                    "label": "朋友节点-2",
                    "enable": True,
                    "upload_bytes": 120 * 1024 ** 2,
                    "download_bytes": 960 * 1024 ** 2,
                    "used_bytes": 1080 * 1024 ** 2,
                    "total_bytes": 100 * 1024 ** 3,
                    "used_pct": 1.05,
                    "expire_ts": now + 26 * 86400,
                    "days_to_expire": 26,
                    "reset_day": 1,
                    "days_to_reset": 14,
                    "limit_ip": 5,
                    "online_ip_count": 0,
                    "recorded_ip_count": 1,
                    "recent_ips": [],
                    "sub_url": "https://demo-vps-01.example.com:8443/sub/charlie/clash.yaml",
                    "sub_url_masked": "https://demo-vps-01.example.com:8443/sub/ch****ie/clash.yaml",
                    "header_synced": True,
                },
            ],
        }

    def set_abuse_ack(self, email: str, action: str) -> dict:
        em = str(email or "").strip()[:128]
        now = int(time.time())
        if action == "restore":
            self.abuse_acks.pop(em, None)
            return {"ok": True, "email": em, "action": "restore", "until_ts": 0}
        if action == "ack_24h":
            until_ts = now + 86400
            self.abuse_acks[em] = {"mode": "ack_24h", "until_ts": until_ts, "updated_at": now}
            return {"ok": True, "email": em, "action": "ack_24h", "until_ts": until_ts}
        if action == "exempt":
            self.abuse_acks[em] = {"mode": "exempt", "until_ts": 0, "updated_at": now}
            return {"ok": True, "email": em, "action": "exempt", "until_ts": 0}
        raise ValueError("invalid action")

    def analytics(self, range_key: str = "24h", email_filter: str = "all") -> dict:
        now = int(time.time())
        step = {"1h": 300, "24h": 3600, "7d": 21600, "30d": 86400}.get(range_key, 3600)
        n = {"1h": 12, "24h": 24, "7d": 28, "30d": 30}.get(range_key, 24)
        all_records = [
            {"email": "bob", "ip": "203.0.113.88", "location": "中国 · 上海 · 上海市", "isp": "Example Telecom", "up_bytes": 290 * 1024 ** 2, "down_bytes": 7120 * 1024 ** 2, "total_bytes": 7410 * 1024 ** 2, "hit_count": 318, "max_concurrent": 2, "first_seen": now - 21 * 3600, "last_seen": now - 25},
            {"email": "bob", "ip": "192.0.2.15", "location": "中国 · 广东 · 深圳市", "isp": "Example Mobile", "up_bytes": 190 * 1024 ** 2, "down_bytes": 4770 * 1024 ** 2, "total_bytes": 4960 * 1024 ** 2, "hit_count": 196, "max_concurrent": 2, "first_seen": now - 16 * 3600, "last_seen": now - 95},
            {"email": "alice", "ip": "198.51.100.42", "location": "日本 · 东京", "isp": "Example Fiber", "up_bytes": 620 * 1024 ** 2, "down_bytes": 4820 * 1024 ** 2, "total_bytes": 5440 * 1024 ** 2, "hit_count": 412, "max_concurrent": 1, "first_seen": now - 23 * 3600, "last_seen": now - 40},
            {"email": "charlie", "ip": "198.51.100.77", "location": "中国 · 浙江 · 杭州市", "isp": "Example Unicom", "up_bytes": 120 * 1024 ** 2, "down_bytes": 960 * 1024 ** 2, "total_bytes": 1080 * 1024 ** 2, "hit_count": 64, "max_concurrent": 1, "first_seen": now - 10 * 3600, "last_seen": now - 4 * 3600},
        ]
        recs = [r for r in all_records if email_filter == "all" or r["email"] == email_filter]
        buckets = []
        for i in range(n):
            ts = ((now - (n - 1 - i) * step) // step) * step
            a = int((140 + 95 * abs(math.sin(i * 0.4))) * 1024 ** 2) if email_filter in ("all", "alice") else 0
            b = int((360 + 240 * abs(math.cos(i * 0.3))) * 1024 ** 2) if email_filter in ("all", "bob") else 0
            c = int((45 + 30 * abs(math.sin(i * 0.7))) * 1024 ** 2) if (email_filter in ("all", "charlie") and i % 3 == 0) else 0
            by_em = {}
            if a:
                by_em["alice"] = a
            if b:
                by_em["bob"] = b
            if c:
                by_em["charlie"] = c
            tot = a + b + c
            buckets.append({"bucket_ts": ts, "up_bytes": int(tot * 0.12), "down_bytes": int(tot * 0.88), "unique_ips": len(by_em) + (1 if b else 0), "by_email": by_em})

        raw_summary = [
            {"email": "alice", "unique_ips_24h": 1, "unique_regions_24h": 1, "unique_cities_24h": 1, "bytes_24h": 5440 * 1024 ** 2, "max_concurrent_ips": 1, "raw_risk_level": "ok", "reasons": []},
            {"email": "bob", "unique_ips_24h": 2, "unique_regions_24h": 2, "unique_cities_24h": 2, "bytes_24h": 12370 * 1024 ** 2, "max_concurrent_ips": 2, "raw_risk_level": "high", "reasons": ["跨 2 个地区且存在并发多 IP"]},
            {"email": "charlie", "unique_ips_24h": 1, "unique_regions_24h": 1, "unique_cities_24h": 1, "bytes_24h": 1080 * 1024 ** 2, "max_concurrent_ips": 1, "raw_risk_level": "ok", "reasons": []},
        ]
        summary = []
        for item in raw_summary:
            ack = self.abuse_acks.get(item["email"])
            ack_mode = ""
            ack_until = 0
            suppressed = False
            if ack:
                if ack["mode"] == "exempt":
                    ack_mode = "exempt"
                    suppressed = True
                elif ack["mode"] == "ack_24h" and ack["until_ts"] > now:
                    ack_mode = "ack_24h"
                    ack_until = ack["until_ts"]
                    suppressed = True
            row = dict(item)
            row["risk_level"] = "ok" if suppressed else item["raw_risk_level"]
            row["suppressed"] = suppressed
            row["ack_mode"] = ack_mode
            row["ack_until"] = ack_until
            summary.append(row)

        return {
            "ok": True,
            "range": range_key,
            "email": email_filter,
            "bucket_sec": step,
            "tracking_since": now - 7 * 86400,
            "tracked_by_email": {
                "alice": {"total_bytes": 5440 * 1024 ** 2},
                "bob": {"total_bytes": 12370 * 1024 ** 2},
                "charlie": {"total_bytes": 1080 * 1024 ** 2},
            },
            "ip_records": recs,
            "buckets": buckets,
            "abuse_summary": summary,
        }

    def warp_status(self) -> dict:
        return {
            "ts": int(time.time()),
            "cached": False,
            "cache_age_sec": 0,
            "service_active": True,
            "socks_ok": True,
            "socks_ms": 0.4,
            "endpoint": "162.159.192.5:2408",
            "config_dual_stack": True,
            "resolve_strategy": "auto",
            "ipv6_egress": "2001:db8:bac5:4303::1cc",
            "ipv4_egress": "198.51.100.105",
            "primary_egress": "2001:db8:bac5:4303::1cc",
            "warp": "on",
            "colo": "NRT",
            "cf_loc": "JP",
            "iron_rule_1_ok": True,
            "gemini_cc": "JPN",
            "gemini_ok": True,
            "probe_error": "",
        }

    def warp_logs(self) -> dict:
        return {
            "ok": True,
            "path": "/var/log/warp-gemini-watchdog.log",
            "lines": [
                "[2026-11-28 03:00:02] OK: ep=162.159.192.1:2408 ip=2001:db8:bac5:4301::182 gemini_cc=JPN",
                "[2026-11-28 03:30:04] ALERT: Gemini unhealthy (ep=162.159.192.1:2408 cc='CHN'), rotating WARP endpoint...",
                "[2026-11-28 03:30:09] TRY: ep=162.159.192.5:2408 -> ok=True ip=2001:db8:bac5:4303::1cc cc='JPN'",
                "[2026-11-28 03:30:09] HEALED: switched 162.159.192.1:2408 -> 162.159.192.5:2408 (gemini_cc=JPN)",
                "[2026-11-28 04:00:02] OK: ep=162.159.192.5:2408 ip=2001:db8:bac5:4303::1cc gemini_cc=JPN",
            ],
        }

    def security(self) -> dict:
        return {
            "ts": int(time.time()),
            "cert": {"path": "/etc/ssl/certs/demo-fullchain.pem", "configured": True, "ok": True, "issuer": "Let's Encrypt", "not_after": "2026-12-28 12:00:00 GMT", "days_left": 30.2, "hours_left": 725.0, "short_lived": False, "warn": False},
            "crons": [
                {"name": "sync-sub-info", "schedule": "*/5 * * * *", "exists": True, "desc": "同步订阅流量响应头"},
                {"name": "warp-watchdog", "schedule": "*/30 * * * *", "exists": True, "desc": "定时巡检 WARP 出口地区"},
                {"name": "liteops-sampler.timer", "schedule": "*/1 * * * *", "exists": True, "desc": "采集指标与用户 IP 增量"},
            ],
            "port_matrix": [
                {"port": 443, "proto": "tcp", "role": "Reality-TCP", "note": "主力入站", "listening": True, "process": "xray"},
                {"port": 34567, "proto": "udp", "role": "Hysteria2-UDP", "note": "备用入站", "listening": True, "process": "xray"},
                {"port": 8443, "proto": "tcp", "role": "Nginx HTTPS / LiteOps", "note": "反代入口", "listening": True, "process": "nginx"},
                {"port": 40000, "proto": "tcp", "role": "Wireproxy SOCKS5", "note": "仅回环", "listening": True, "process": "wireproxy"},
                {"port": 18443, "proto": "tcp", "role": "LiteOps Backend", "note": "仅 127.0.0.1", "listening": True, "process": "python3"},
                {"port": 22, "proto": "tcp", "role": "OpenSSH", "note": "受 fail2ban 保护", "listening": True, "process": "sshd"},
            ],
            "fail2ban": {"installed": True, "jails": ["sshd"], "sshd_banned_now": 2, "sshd_banned_total": 64, "sshd_failed_now": 1},
            "ssh_failed_24h": 412,
        }

    def server_info(self) -> dict:
        return {
            "ts": int(time.time()),
            "hostname": "demo-vps-01",
            "os": "Debian GNU/Linux 12 (bookworm)",
            "kernel": "6.12.95+deb12-amd64",
            "arch": "x86_64",
            "virt": "kvm",
            "timezone": "Asia/Tokyo",
            "cpu_model": "AMD EPYC 7402P Processor",
            "cpu_cores": 1,
            "cpu_mhz": "2800 MHz",
            "interfaces": [
                {"name": "lo", "state": "UNKNOWN", "addrs": ["127.0.0.1/8", "::1/128"]},
                {"name": "eth0", "state": "UP", "addrs": ["203.0.113.10/24", "2001:db8::10/64"]},
            ],
            "routes": ["default via 203.0.113.1 dev eth0"],
            "dns": ["1.1.1.1", "8.8.8.8"],
            "sysctls": [
                {"key": "net.ipv4.tcp_congestion_control", "value": "bbr"},
                {"key": "net.core.default_qdisc", "value": "fq"},
                {"key": "vm.swappiness", "value": "60"},
            ],
            "filesystems": [{"device": "/dev/vda1", "fstype": "ext4", "size_mb": 15360, "used_mb": 2450, "avail_mb": 12910, "use_pct": "16%", "mount": "/"}],
            "tools": {"python3": "3.11.2", "nginx": "1.22.1", "openssl": "OpenSSL 3.0.15", "curl": "curl 7.88.1", "wireproxy": "v1.0.9", "xray": "Xray 26.10.21"},
            "processes": [
                {"pid": 1420, "user": "root", "comm": "x-ui", "cpu_pct": 0.4, "rss_mb": 116.4, "etime": "14-06:23:10", "cmd": "/usr/local/x-ui/x-ui"},
                {"pid": 1438, "user": "root", "comm": "xray", "cpu_pct": 3.8, "rss_mb": 64.2, "etime": "14-06:23:09", "cmd": "bin/xray-linux-amd64 -c bin/config.json"},
                {"pid": 1592, "user": "root", "comm": "wireproxy", "cpu_pct": 0.6, "rss_mb": 29.8, "etime": "14-05:23:00", "cmd": "/usr/bin/wireproxy -c /etc/wireguard/proxy.conf"},
                {"pid": 844, "user": "root", "comm": "fail2ban-server", "cpu_pct": 0.1, "rss_mb": 26.1, "etime": "14-06:23:12", "cmd": "/usr/bin/python3 /usr/bin/fail2ban-server -xf start"},
                {"pid": 2104, "user": "liteops", "comm": "python3", "cpu_pct": 0.2, "rss_mb": 24.6, "etime": "06:15:40", "cmd": "/usr/bin/python3 -B -m liteops.server --config /etc/liteops/config.json"},
                {"pid": 912, "user": "www-data", "comm": "nginx", "cpu_pct": 0.1, "rss_mb": 15.6, "etime": "14-06:23:11", "cmd": "nginx: worker process"},
            ],
        }

    def list_dir(self, path: str) -> dict:
        p = path.rstrip("/") or "/"
        items = self.fs_dirs.get(p)
        if items is None:
            return {"ok": False, "error": f"Demo 目录不存在: {p}"}
        now = int(time.time())
        entries = []
        for name, typ, sz, oct_m in items:
            full = f"/{name}" if p == "/" else f"{p}/{name}"
            entries.append(
                {
                    "name": name,
                    "path": full,
                    "type": typ,
                    "size": sz,
                    "mode": "drwxr-xr-x" if typ == "dir" else "-rw-r--r--",
                    "octal": oct_m,
                    "owner": "root",
                    "group": "root",
                    "mtime": now - 3600,
                    "restricted": name == "shadow",
                }
            )
        parent = None if p == "/" else ("/" if "/" not in p.lstrip("/") else p.rsplit("/", 1)[0])
        return {"ok": True, "path": p, "parent": parent, "truncated": False, "total": len(entries), "entries": entries}

    def read_file(self, path: str) -> dict:
        if path == "/etc/shadow":
            return {"ok": False, "error": "安全红线：禁止通过 Web 控制台读取私钥、密码或数据库原文件"}
        txt = self.fs_files.get(path)
        if txt is None:
            return {"ok": False, "error": "Demo 文件不存在"}
        return {"ok": True, "path": path, "binary": False, "size": len(txt.encode()), "mtime": int(time.time()), "truncated": False, "redacted": "[REDACTED_BY_SECURITY_POLICY]" in txt, "content": txt}

    def clash_profiles(self) -> dict:
        items = []
        for k, txt in self.clash_files.items():
            raw = txt.encode("utf-8")
            items.append({"profile": k, "label": f"{k} (Demo)", "path": f"/var/www/sub/{k}/clash.yaml", "exists": True, "size": len(raw), "mtime": int(time.time()) - 1800, "sha256": hashlib.sha256(raw).hexdigest(), "backup_count": 2})
        return {"ok": True, "profiles": items}

    def read_clash(self, profile: str) -> tuple[int, dict]:
        txt = self.clash_files.get(profile)
        if txt is None:
            return 404, {"error": "unknown profile"}
        raw = txt.encode("utf-8")
        return 200, {
            "ok": True,
            "profile": profile,
            "label": f"{profile} (Demo)",
            "path": f"/var/www/sub/{profile}/clash.yaml",
            "size": len(raw),
            "mtime": int(time.time()) - 1800,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "content": txt,
            "backups": [
                {"name": f"{profile}_20261128_020000.yaml", "size": len(raw), "mtime": int(time.time()) - 7200},
                {"name": f"{profile}_20261127_180000.yaml", "size": len(raw) - 24, "mtime": int(time.time()) - 36000},
            ],
        }
