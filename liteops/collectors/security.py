"""Security posture collector: SSL cert expiry, listening ports, cron jobs, SSH/fail2ban."""
import json
import os
import subprocess
import threading
import time

_LOCK = threading.Lock()
_CACHE_TS = 0.0
_CACHE_DATA: dict = {}


def get_cron_jobs(cfg: dict) -> list[dict]:
    jobs = []
    for item_cfg in (cfg.get("security") or {}).get("cron_files", []):
        name = item_cfg.get("name", "")
        path = item_cfg.get("path", "")
        desc = item_cfg.get("desc", "")
        item = {"name": name, "path": path, "desc": desc, "exists": False, "schedule": "", "line": ""}
        if path and os.path.exists(path):
            item["exists"] = True
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        s = line.strip()
                        if s and not s.startswith("#"):
                            item["line"] = s
                            parts = s.split()
                            if len(parts) >= 5:
                                item["schedule"] = " ".join(parts[:5])
                            break
            except OSError:
                pass
        jobs.append(item)

    timer_active = False
    try:
        r = subprocess.run(["systemctl", "is-active", "liteops-sampler.timer"], capture_output=True, text=True, timeout=3)
        timer_active = r.stdout.strip() == "active"
    except Exception:
        pass
    jobs.append(
        {
            "name": "liteops-sampler.timer",
            "path": "/etc/systemd/system/liteops-sampler.timer",
            "desc": "定时采集系统指标与流量增量（30 天自动清理）",
            "exists": timer_active,
            "schedule": "*/1 * * * *",
            "line": "systemd timer active" if timer_active else "inactive",
        }
    )
    return jobs


def get_security_overview(cfg: dict, force: bool = False) -> dict:
    global _CACHE_TS, _CACHE_DATA
    now = time.time()
    with _LOCK:
        if not force and _CACHE_DATA and (now - _CACHE_TS) < 15.0:
            return _CACHE_DATA

    helper = cfg.get("helper_path", "/opt/liteops/liteops/helper.py")
    scfg = cfg.get("security") or {}
    watch_ports = scfg.get("watch_ports", [])
    crons = get_cron_jobs(cfg)

    cert = {
        "path": scfg.get("cert_path", ""),
        "configured": bool(scfg.get("cert_path")),
        "ok": False,
        "issuer": "",
        "not_before": "",
        "not_after": "",
        "days_left": None,
        "hours_left": None,
        "short_lived": False,
        "warn": False,
        "error": "",
    }
    raw_ports = []
    fail2ban = {"installed": False, "jails": [], "sshd_banned_now": 0, "sshd_banned_total": 0, "sshd_failed_now": 0, "banned_ips": []}
    ssh_failed_24h = 0
    helper_err = ""

    try:
        r = subprocess.run(
            ["sudo", "-n", "/usr/bin/python3", "-B", helper, "security-snapshot"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if r.returncode == 0 and r.stdout.strip():
            snap = json.loads(r.stdout)
            raw_ports = snap.get("ports", [])
            fail2ban = snap.get("fail2ban", fail2ban)
            ssh_failed_24h = int(snap.get("ssh_failed_24h", 0))
            if snap.get("cert"):
                cert = snap["cert"]
        else:
            helper_err = r.stderr.strip() or r.stdout.strip()
    except Exception as e:
        helper_err = str(e)

    port_matrix = []
    for exp in watch_ports:
        pnum = int(exp.get("port", 0))
        proto = str(exp.get("proto", "tcp"))
        matches = [p for p in raw_ports if p["port"] == pnum and p["proto"].startswith(proto)]
        port_matrix.append(
            {
                "port": pnum,
                "proto": proto,
                "role": exp.get("role", ""),
                "note": exp.get("note", ""),
                "listening": len(matches) > 0,
                "binds": sorted({m["addr"] for m in matches}),
                "process": matches[0]["process"] if matches else "",
            }
        )

    result = {
        "ts": int(now),
        "cert": cert,
        "crons": crons,
        "port_matrix": port_matrix,
        "all_listening": raw_ports[:40],
        "fail2ban": fail2ban,
        "ssh_failed_24h": ssh_failed_24h,
        "helper_error": helper_err,
    }
    with _LOCK:
        _CACHE_TS = now
        _CACHE_DATA = result
    return result
