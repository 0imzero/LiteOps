"""Read-only 3X-UI multi-user traffic, online IP, and optional subscription header cross-checker."""
import calendar
import datetime
import json
import os
import re
import subprocess
import threading
import time

_CACHE_LOCK = threading.Lock()
_CACHE_TS = 0.0
_CACHE_DATA: dict = {}


def _mask_sub_url(url: str) -> str:
    if not url:
        return ""
    m = re.match(r"^(https?://[^/]+(?:/[^/]+)*?/)([^/]+)(/[^/]+)$", url)
    if not m:
        return url
    tok = m.group(2)
    masked = tok[:2] + "****" + tok[-2:] if len(tok) > 5 else "****"
    return f"{m.group(1)}{masked}{m.group(3)}"


def _mask_ip(ip: str) -> str:
    if "." in ip:
        p = ip.split(".")
        if len(p) == 4:
            return f"{p[0]}.{p[1]}.*.*"
    if ":" in ip:
        p = ip.split(":")
        return ":".join(p[:3]) + ":*"
    return ip


def _parse_inc_file(path: str) -> dict:
    res = {"exists": False, "upload": 0, "download": 0, "total": 0, "expire": 0, "mtime": 0, "raw": ""}
    if not path or not os.path.exists(path):
        return res
    try:
        res["mtime"] = int(os.path.getmtime(path))
        with open(path, "r", encoding="utf-8") as f:
            txt = f.read().strip()
        res["exists"] = True
        m = re.search(r'"([^"]+)"', txt)
        if m:
            hdr = m.group(1)
            res["raw"] = hdr
            for kv in hdr.split(";"):
                kv = kv.strip()
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    if k in ("upload", "download", "total", "expire"):
                        try:
                            res[k] = int(v)
                        except ValueError:
                            pass
    except OSError:
        pass
    return res


def _days_until_reset(reset_day: int) -> int:
    today = datetime.date.today()
    day = max(1, min(28, int(reset_day or 1)))
    if today.day < day:
        nxt = datetime.date(today.year, today.month, day)
    else:
        y = today.year + (1 if today.month == 12 else 0)
        m = 1 if today.month == 12 else today.month + 1
        last_d = calendar.monthrange(y, m)[1]
        nxt = datetime.date(y, m, min(day, last_d))
    return (nxt - today).days


def get_users_traffic(cfg: dict, force: bool = False, db=None) -> dict:
    global _CACHE_TS, _CACHE_DATA
    now = time.time()
    with _CACHE_LOCK:
        if not force and _CACHE_DATA and (now - _CACHE_TS) < 5.0:
            return _CACHE_DATA

    helper = cfg.get("helper_path", "/opt/liteops/liteops/helper.py")
    xcfg = cfg.get("xui") or {}
    aliases = xcfg.get("user_aliases") or {}
    sub_urls = xcfg.get("sub_urls") or {}
    sub_info_files = xcfg.get("sub_info_files") or {}
    fallback_totals = xcfg.get("fallback_totals") or {}
    default_reset = int(xcfg.get("default_reset_day", 1) or 1)

    try:
        r = subprocess.run(
            ["sudo", "-n", "/usr/bin/python3", "-B", helper, "xui-read"],
            capture_output=True,
            text=True,
            timeout=14,
        )
        if r.returncode != 0:
            return {"ok": False, "error": r.stderr.strip() or r.stdout.strip() or "读取 x-ui.db 失败", "users": []}
        raw = json.loads(r.stdout)
    except Exception as e:
        return {"ok": False, "error": str(e), "users": []}

    inbounds = raw.get("inbounds", [])
    traffics = raw.get("traffics", [])
    client_ips = raw.get("client_ips", {})

    geo_map = {}
    if db is not None:
        all_ips = []
        for entries in client_ips.values():
            for it in entries:
                if isinstance(it, dict) and it.get("ip"):
                    all_ips.append(str(it["ip"]).strip())
        if all_ips:
            try:
                from liteops.collectors.geoip import resolve_ips_cached

                geo_map = resolve_ips_cached(db, all_ips, max_remote=5)
            except Exception:
                geo_map = {}

    agg: dict[str, dict] = {}
    for row in traffics:
        em = row["email"]
        cur = agg.setdefault(
            em,
            {
                "up": 0,
                "down": 0,
                "total": 0,
                "expiry_time": 0,
                "enable": True,
                "reset_day": default_reset,
                "last_online": 0,
                "limit_ip": 0,
            },
        )
        cur["up"] += int(row.get("up", 0))
        cur["down"] += int(row.get("down", 0))
        if row.get("total", 0) > cur["total"]:
            cur["total"] = int(row["total"])
        if row.get("expiry_time", 0) > cur["expiry_time"]:
            cur["expiry_time"] = int(row["expiry_time"])
        cur["enable"] = cur["enable"] and bool(row.get("enable", True))
        if row.get("reset_day"):
            cur["reset_day"] = int(row["reset_day"])
        if row.get("last_online", 0) > cur["last_online"]:
            cur["last_online"] = int(row["last_online"])
        if row.get("limit_ip", 0) > cur["limit_ip"]:
            cur["limit_ip"] = int(row["limit_ip"])

    ordered_emails = list(aliases.keys()) + sorted(e for e in agg.keys() if e not in aliases)
    for e in client_ips.keys():
        if e not in ordered_emails:
            ordered_emails.append(e)

    users = []
    now_int = int(now)

    for em in ordered_emails:
        st = agg.get(em, {})
        up = int(st.get("up", 0))
        down = int(st.get("down", 0))
        used = up + down
        total = int(st.get("total") or fallback_totals.get(em, 0) or 0)
        used_pct = round(used * 100.0 / total, 2) if total > 0 else 0.0

        exp_raw = int(st.get("expiry_time", 0))
        exp_ts = int(exp_raw / 1000) if exp_raw > 10_000_000_000 else exp_raw
        days_to_expire = max(0, int((exp_ts - now_int) / 86400)) if exp_ts > 0 else None

        inc_file = sub_info_files.get(em, "")
        inc = _parse_inc_file(inc_file) if inc_file else {"exists": False}
        inc_used = inc.get("upload", 0) + inc.get("download", 0)
        header_synced = bool(inc.get("exists")) and abs(inc_used - used) < 50 * 1024 * 1024

        raw_ips = client_ips.get(em, [])
        ip_list = []
        active_15m = 0
        for item in raw_ips:
            if isinstance(item, dict) and item.get("ip"):
                ts_val = int(item.get("timestamp", 0))
                if ts_val > 10_000_000_000:
                    ts_val = int(ts_val / 1000)
                age = now_int - ts_val if ts_val > 0 else 999999
                is_recent = age <= 900
                if is_recent:
                    active_15m += 1
                g = geo_map.get(item["ip"], {})
                loc_parts = [p for p in [g.get("country"), g.get("region"), g.get("city")] if p]
                ip_list.append(
                    {
                        "ip": item["ip"],
                        "ip_masked": _mask_ip(item["ip"]),
                        "location": "·".join(dict.fromkeys(loc_parts)) if loc_parts else "",
                        "isp": g.get("isp", ""),
                        "last_seen": ts_val,
                        "recent": is_recent,
                    }
                )
        ip_list.sort(key=lambda x: x["last_seen"], reverse=True)

        limit_ip = int(st.get("limit_ip", 0))
        reset_day = int(st.get("reset_day") or default_reset)
        sub_url = str(sub_urls.get(em, ""))

        users.append(
            {
                "email": em,
                "label": str(aliases.get(em) or em),
                "enable": bool(st.get("enable", True)),
                "upload_bytes": up,
                "download_bytes": down,
                "used_bytes": used,
                "total_bytes": total,
                "used_pct": used_pct,
                "expire_ts": exp_ts,
                "days_to_expire": days_to_expire,
                "reset_day": reset_day,
                "days_to_reset": _days_until_reset(reset_day),
                "limit_ip": limit_ip,
                "online_ip_count": active_15m,
                "recorded_ip_count": len(ip_list),
                "recent_ips": ip_list[:10],
                "sub_url": sub_url,
                "sub_url_masked": _mask_sub_url(sub_url) if sub_url else "",
                "header_synced": header_synced,
                "header_mtime": inc.get("mtime", 0),
                "header_raw": inc.get("raw", ""),
                "has_inc_check": bool(inc_file),
            }
        )

    result = {
        "ok": True,
        "ts": now_int,
        "inbounds": inbounds,
        "users": users,
    }
    with _CACHE_LOCK:
        _CACHE_TS = now
        _CACHE_DATA = result
    return result
