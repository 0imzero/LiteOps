"""Optional WARP (Wireproxy SOCKS5) dual-stack & Gemini region eligibility monitor."""
import os
import re
import socket
import subprocess
import threading
import time

BLOCKED_REGIONS = {"CHN", "HKG", "MAC", "RUS", "BLR", "IRN", "PRK", "SYR", "CUB", ""}

_LOCK = threading.Lock()
_CACHE_TS = 0.0
_FORCE_TS = 0.0
_CACHE_DATA: dict = {}


def _parse_proxy_conf_safe(proxy_conf: str) -> dict:
    """Only parse Endpoint and Address family presence. NEVER read or return PrivateKey."""
    res = {"endpoint": "", "has_ipv4_addr": False, "has_ipv6_addr": False, "dual_stack_ok": False, "resolve_strategy": ""}
    if not proxy_conf or not os.path.exists(proxy_conf):
        return res
    try:
        with open(proxy_conf, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#"):
                    continue
                if re.match(r"^Endpoint\s*=", s, re.I):
                    res["endpoint"] = s.split("=", 1)[1].strip()
                elif re.match(r"^Address\s*=", s, re.I):
                    val = s.split("=", 1)[1]
                    if "." in val:
                        res["has_ipv4_addr"] = True
                    if ":" in val:
                        res["has_ipv6_addr"] = True
                elif re.match(r"^ResolveStrategy\s*=", s, re.I):
                    res["resolve_strategy"] = s.split("=", 1)[1].strip()
        res["dual_stack_ok"] = res["has_ipv4_addr"] and res["has_ipv6_addr"]
    except OSError:
        pass
    return res


def _check_socks_port(socks_addr: str) -> tuple[bool, float]:
    host, port_s = socks_addr.rsplit(":", 1) if ":" in socks_addr else ("127.0.0.1", "40000")
    t0 = time.monotonic()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(2.0)
    try:
        s.connect((host, int(port_s)))
        return True, round((time.monotonic() - t0) * 1000.0, 1)
    except OSError:
        return False, 0.0
    finally:
        s.close()


def _curl_via_warp(socks_addr: str, url: str, extra_args: list[str] = None, timeout: int = 9) -> tuple[bool, str, str]:
    argv = ["curl", "-sS", "--max-time", str(timeout), "--socks5-hostname", socks_addr]
    if extra_args:
        argv.extend(extra_args)
    argv.append(url)
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout + 2)
        if r.returncode != 0:
            return False, "", r.stderr.strip() or f"curl rc={r.returncode}"
        return True, r.stdout, ""
    except Exception as e:
        return False, "", str(e)


def get_warp_status(cfg: dict, force: bool = False) -> dict:
    global _CACHE_TS, _FORCE_TS, _CACHE_DATA
    now = time.time()
    with _LOCK:
        if _CACHE_DATA:
            if not force and (now - _CACHE_TS) < 60.0:
                out = dict(_CACHE_DATA)
                out["cached"] = True
                out["cache_age_sec"] = int(now - _CACHE_TS)
                return out
            if force and (now - _FORCE_TS) < 15.0:
                out = dict(_CACHE_DATA)
                out["cached"] = True
                out["throttled"] = True
                out["cache_age_sec"] = int(now - _CACHE_TS)
                return out

    wcfg = cfg.get("warp") or {}
    service_name = wcfg.get("service_name", "wireproxy")
    proxy_conf = wcfg.get("proxy_conf", "/etc/wireguard/proxy.conf")
    socks_addr = wcfg.get("socks_addr", "127.0.0.1:40000")
    probe_gemini = bool(wcfg.get("probe_gemini", True))

    conf = _parse_proxy_conf_safe(proxy_conf)
    socks_ok, socks_ms = _check_socks_port(socks_addr)

    svc_active = False
    try:
        r = subprocess.run(["systemctl", "is-active", service_name], capture_output=True, text=True, timeout=4)
        svc_active = r.stdout.strip() == "active"
    except Exception:
        pass

    trace = {"ip": "", "ipv4": "", "ipv6": "", "warp": "", "colo": "", "loc": ""}
    gemini_cc = ""
    gemini_ok = False
    probe_error = ""

    if socks_ok:
        ok, body, err = _curl_via_warp(socks_addr, "https://www.cloudflare.com/cdn-cgi/trace", timeout=8)
        if ok:
            kv = dict(line.split("=", 1) for line in body.splitlines() if "=" in line)
            trace["ip"] = kv.get("ip", "")
            trace["warp"] = kv.get("warp", "")
            trace["colo"] = kv.get("colo", "")
            trace["loc"] = kv.get("loc", "")
            if ":" in trace["ip"]:
                trace["ipv6"] = trace["ip"]
            elif "." in trace["ip"]:
                trace["ipv4"] = trace["ip"]
        else:
            probe_error = err

        # IPv4-specific trace endpoint so dual-stack wireproxy reports IPv4 cleanly
        ok4, body4, _ = _curl_via_warp(socks_addr, "https://1.1.1.1/cdn-cgi/trace", timeout=6)
        if ok4:
            kv4 = dict(line.split("=", 1) for line in body4.splitlines() if "=" in line)
            if "." in kv4.get("ip", ""):
                trace["ipv4"] = kv4.get("ip", "")

        if probe_gemini and trace["warp"] == "on":
            gok, html, gerr = _curl_via_warp(
                socks_addr,
                "https://gemini.google.com/app",
                [
                    "-L",
                    "-A",
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                ],
                timeout=10,
            )
            if gok:
                m = re.findall(r',2,1,200,"([A-Z]{2,3})"', html)
                if m:
                    gemini_cc = m[0]
                    gemini_ok = gemini_cc not in BLOCKED_REGIONS
                else:
                    probe_error = "Gemini 页面未解析出地区码"
            else:
                probe_error = gerr

    ipv6_egress_ok = bool(trace["ipv6"]) and (":" in trace["ipv6"])
    iron_rule_1_ok = conf["dual_stack_ok"] and ipv6_egress_ok

    data = {
        "ts": int(now),
        "cached": False,
        "cache_age_sec": 0,
        "service_active": svc_active,
        "socks_ok": socks_ok,
        "socks_ms": socks_ms,
        "socks_addr": socks_addr,
        "endpoint": conf["endpoint"],
        "config_dual_stack": conf["dual_stack_ok"],
        "resolve_strategy": conf["resolve_strategy"],
        "ipv6_egress": trace["ipv6"],
        "ipv4_egress": trace["ipv4"],
        "primary_egress": trace["ip"],
        "warp": trace["warp"],
        "colo": trace["colo"],
        "cf_loc": trace["loc"],
        "iron_rule_1_ok": iron_rule_1_ok,
        "probe_gemini": probe_gemini,
        "gemini_cc": gemini_cc,
        "gemini_ok": gemini_ok,
        "has_watchdog": bool(wcfg.get("watchdog_script")),
        "probe_error": probe_error,
    }
    with _LOCK:
        _CACHE_TS = now
        if force:
            _FORCE_TS = now
        _CACHE_DATA = data
    return data


def invalidate_warp_cache() -> None:
    global _CACHE_TS, _FORCE_TS
    with _LOCK:
        _CACHE_TS = 0.0
        _FORCE_TS = 0.0


def get_watchdog_logs(cfg: dict, lines: int = 100) -> dict:
    log_path = (cfg.get("warp") or {}).get("watchdog_log", "/var/log/warp-gemini-watchdog.log")
    n = max(10, min(300, int(lines)))
    if not log_path or not os.path.exists(log_path):
        return {"ok": True, "path": log_path, "lines": [], "size": 0}
    try:
        st = os.stat(log_path)
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            all_lines = f.read().splitlines()
        return {
            "ok": True,
            "path": log_path,
            "size": st.st_size,
            "mtime": int(st.st_mtime),
            "lines": all_lines[-n:],
        }
    except OSError as e:
        return {"ok": False, "error": str(e), "lines": []}
