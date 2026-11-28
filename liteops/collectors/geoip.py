"""Lightweight GeoIP resolver with permanent SQLite caching (ip-api.com zh-CN)."""
import ipaddress
import json
import time
import urllib.request

from liteops.db import OpsDB

GEO_TTL_SEC = 30 * 86400


def _is_private_ip(ip: str) -> bool:
    try:
        obj = ipaddress.ip_address(ip)
        return obj.is_private or obj.is_loopback or obj.is_reserved or obj.is_multicast
    except ValueError:
        return True


def _query_ip_api(ip: str, timeout: float = 2.5) -> dict:
    url = f"http://ip-api.com/json/{ip}?lang=zh-CN&fields=status,country,regionName,city,isp,as"
    req = urllib.request.Request(url, headers={"User-Agent": "LiteOps/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    if data.get("status") != "success":
        return {}
    return {
        "ip": ip,
        "country": data.get("country", ""),
        "region": data.get("regionName", ""),
        "city": data.get("city", ""),
        "isp": data.get("isp", ""),
        "asn": data.get("as", ""),
        "updated_at": int(time.time()),
    }


def resolve_ips_cached(db: OpsDB, ips: list[str], max_remote: int = 8) -> dict[str, dict]:
    clean = [ip.strip() for ip in dict.fromkeys(ips) if ip and ip != "unknown"]
    if not clean:
        return {}
    now = int(time.time())
    cached = db.get_geo_batch(clean)
    fetched = 0
    for ip in clean:
        existing = cached.get(ip)
        if existing and (now - int(existing.get("updated_at", 0))) < GEO_TTL_SEC:
            continue
        if _is_private_ip(ip):
            geo = {"ip": ip, "country": "内网/本地", "region": "", "city": "", "isp": "Local", "asn": "", "updated_at": now}
            db.upsert_geo(geo)
            cached[ip] = geo
            continue
        if fetched >= max_remote:
            continue
        try:
            geo = _query_ip_api(ip)
            if geo:
                db.upsert_geo(geo)
                cached[ip] = geo
            fetched += 1
        except Exception:
            fetched += 1
    return cached
