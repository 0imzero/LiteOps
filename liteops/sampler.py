#!/usr/bin/env python3
"""
Lightweight 1-minute user IP/traffic sampler + 5-minute system metrics sampler.
Invoked by liteops-sampler.timer; runs in ~0.2s and exits cleanly.
"""
import argparse
import json
import os
import re
import socket
import subprocess
import time

from liteops.collectors.geoip import resolve_ips_cached
from liteops.collectors.services import get_services_status
from liteops.collectors.system import get_live_metrics
from liteops.config import load_config
from liteops.db import OpsDB


def _latest_warp_state(cfg: dict) -> tuple[bool, str]:
    wcfg = cfg.get("warp") or {}
    if not (cfg.get("modules") or {}).get("warp"):
        return False, ""
    socks = wcfg.get("socks_addr", "127.0.0.1:40000")
    host, port_s = socks.rsplit(":", 1) if ":" in socks else ("127.0.0.1", "40000")
    socks_ok = False
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(1.5)
    try:
        s.connect((host, int(port_s)))
        socks_ok = True
    except OSError:
        socks_ok = False
    finally:
        s.close()

    cc = ""
    log_path = wcfg.get("watchdog_log", "")
    if log_path and os.path.exists(log_path):
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
            for line in reversed(lines[-30:]):
                m = re.search(r"gemini_cc=([A-Z]{2,3})", line)
                if m:
                    cc = m.group(1)
                    break
                if "FAIL:" in line:
                    cc = "ERR"
                    break
        except OSError:
            pass
    return socks_ok, cc


def sample_user_ip_traffic(db: OpsDB, cfg: dict) -> dict:
    if not (cfg.get("modules") or {}).get("xui"):
        return {"ok": True, "inserted": 0, "ips_checked": 0, "skipped": True}
    helper = cfg.get("helper_path", "/opt/liteops/liteops/helper.py")
    now = int(time.time())
    r = subprocess.run(["sudo", "-n", "/usr/bin/python3", "-B", helper, "xui-read"], capture_output=True, text=True, timeout=14)
    if r.returncode != 0 or not r.stdout.strip():
        return {"ok": False, "error": r.stderr.strip() or "xui-read failed"}
    raw = json.loads(r.stdout)

    agg: dict[str, dict] = {}
    for row in raw.get("traffics", []):
        em = row["email"]
        cur = agg.setdefault(em, {"email": em, "up": 0, "down": 0, "active_ips": []})
        cur["up"] += int(row.get("up", 0))
        cur["down"] += int(row.get("down", 0))

    client_ips = raw.get("client_ips", {})
    all_seen_ips = []
    for em, entries in client_ips.items():
        cur = agg.setdefault(em, {"email": em, "up": 0, "down": 0, "active_ips": []})
        recent = []
        fallback_latest = None
        fallback_ts = 0
        for item in entries:
            if not isinstance(item, dict) or not item.get("ip"):
                continue
            ip = str(item["ip"]).strip()
            ts_val = int(item.get("timestamp", 0))
            if ts_val > 10_000_000_000:
                ts_val = int(ts_val / 1000)
            all_seen_ips.append(ip)
            if ts_val >= fallback_ts:
                fallback_ts = ts_val
                fallback_latest = ip
            if now - ts_val <= 180:
                recent.append(ip)
        if not recent and fallback_latest and (now - fallback_ts <= 900):
            recent.append(fallback_latest)
        cur["active_ips"] = list(dict.fromkeys(recent))

    if all_seen_ips:
        resolve_ips_cached(db, all_seen_ips, max_remote=8)

    inserted = db.record_user_ip_snapshot(list(agg.values()), now_ts=now)
    return {"ok": True, "inserted": inserted, "ips_checked": len(set(all_seen_ips))}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="/etc/liteops/config.json")
    ap.add_argument("--users-only", action="store_true")
    args = ap.parse_args()

    cfg = load_config(args.config)
    db = OpsDB(cfg.get("db_path", "/var/lib/liteops/ops.db"))

    try:
        sample_user_ip_traffic(db, cfg)
    except Exception:
        pass

    if args.users_only:
        return

    now = int(time.time())
    if now - db.last_metric_ts() >= 270:
        live = get_live_metrics(cfg.get("thresholds"))
        svcs = get_services_status(cfg)
        warp_ok, gemini_cc = _latest_warp_state(cfg)
        db.record_metric(
            {
                "ts": now,
                "cpu_pct": live["cpu"]["total_pct"],
                "steal_pct": live["cpu"]["steal_pct"],
                "mem_used_mb": live["memory"]["used_mb"],
                "mem_avail_mb": live["memory"]["available_mb"],
                "disk_pct": live["disk"]["used_pct"],
                "load1": live["load"][0],
                "net_rx_bps": live["network"]["rx_bps"],
                "net_tx_bps": live["network"]["tx_bps"],
                "warp_ok": warp_ok,
                "gemini_cc": gemini_cc,
                "svc_ok_count": svcs["ok_count"],
            }
        )


if __name__ == "__main__":
    main()
