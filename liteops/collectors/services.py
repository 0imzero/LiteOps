"""Config-driven core service collector: zero-fork /proc scan + single batched systemctl call."""
import json
import os
import subprocess
import threading
import time

_CACHE_LOCK = threading.Lock()
_CACHE_TS = 0.0
_CACHE_DATA: dict = {}
_CLK_TCK = os.sysconf(os.sysconf_names["SC_CLK_TCK"]) if hasattr(os, "sysconf") else 100


def _read_boot_uptime() -> float:
    try:
        with open("/proc/uptime", "r", encoding="utf-8") as f:
            return float(f.read().split()[0])
    except Exception:
        return 0.0


def _scan_proc_fast() -> list[dict]:
    sys_up = _read_boot_uptime()
    procs = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return procs

    for name in entries:
        if not name.isdigit():
            continue
        pid = int(name)
        base = f"/proc/{pid}"
        try:
            with open(f"{base}/stat", "r", encoding="utf-8") as f:
                stat_txt = f.read()
            rparen = stat_txt.rfind(")")
            lparen = stat_txt.find("(")
            if lparen == -1 or rparen == -1:
                continue
            comm = stat_txt[lparen + 1 : rparen]
            rest = stat_txt[rparen + 2 :].split()
            ppid = int(rest[1])
            start_ticks = int(rest[19])
            uptime_sec = max(0, int(sys_up - (start_ticks / _CLK_TCK))) if sys_up > 0 else 0

            rss_mb = 0.0
            with open(f"{base}/status", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        rss_mb = round(int(line.split()[1]) / 1024.0, 1)
                        break

            cmdline = ""
            try:
                with open(f"{base}/cmdline", "rb") as f:
                    cmdline = f.read().replace(b"\x00", b" ").decode("utf-8", "replace").strip()
            except OSError:
                pass

            procs.append({"pid": pid, "ppid": ppid, "rss_mb": rss_mb, "uptime_sec": uptime_sec, "comm": comm, "args": cmdline or comm})
        except OSError:
            continue
    return procs


def _batch_systemctl_show(units: list[str]) -> dict[str, dict]:
    if not units:
        return {}
    out: dict[str, dict] = {}
    try:
        r = subprocess.run(
            ["systemctl", "show", "-p", "Id,LoadState,ActiveState,SubState,MainPID,ActiveEnterTimestamp", *units],
            capture_output=True,
            text=True,
            timeout=8,
        )
        blocks = r.stdout.strip().split("\n\n")
        for idx, blk in enumerate(blocks):
            kv = {}
            for line in blk.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    kv[k.strip()] = v.strip()
            uid = kv.get("Id", "").removesuffix(".service")
            key = uid if uid in units else (units[idx] if idx < len(units) else "")
            if key:
                out[key] = kv
    except Exception:
        pass
    return out


def get_services_status(cfg: dict, force: bool = False) -> dict:
    global _CACHE_TS, _CACHE_DATA
    now = time.time()
    with _CACHE_LOCK:
        if not force and _CACHE_DATA and (now - _CACHE_TS) < 3.0:
            return _CACHE_DATA

    configured = [s for s in (cfg.get("services") or []) if isinstance(s, dict) and s.get("name")]
    units = [s["name"] for s in configured]
    procs = _scan_proc_fast()
    proc_by_pid = {p["pid"]: p for p in procs}
    unit_map = _batch_systemctl_show(units)

    items = []
    for spec in configured:
        unit = spec["name"]
        optional = bool(spec.get("optional", False))
        kv = unit_map.get(unit, {})
        installed = kv.get("LoadState") != "not-found" if kv else False
        if optional and not installed:
            continue

        state = kv.get("ActiveState", "unknown") if installed else "not-installed"
        sub_state = kv.get("SubState", "")
        active = state == "active"
        pid = int(kv.get("MainPID") or 0) if kv else 0
        rss_mb, uptime_sec = 0.0, 0
        note = spec.get("note", "")

        if unit == "nginx":
            ng_procs = [p for p in procs if p["comm"] == "nginx"]
            if ng_procs:
                rss_mb = round(sum(p["rss_mb"] for p in ng_procs), 1)
                master = [p for p in ng_procs if p["pid"] == pid] or ng_procs
                uptime_sec = master[0]["uptime_sec"]
                note = f"{len(ng_procs)} 进程 (含 worker)"
        elif pid > 0 and pid in proc_by_pid:
            rss_mb = proc_by_pid[pid]["rss_mb"]
            uptime_sec = proc_by_pid[pid]["uptime_sec"]

        items.append(
            {
                "name": unit,
                "mode": "systemd",
                "installed": installed,
                "active": active,
                "state": state,
                "sub_state": sub_state,
                "pid": pid,
                "rss_mb": rss_mb,
                "uptime_sec": uptime_sec,
                "can_restart": installed,
                "note": note,
            }
        )

        # Auto-detect xray child process when x-ui is present
        if unit == "x-ui" and installed:
            xray_procs = [p for p in procs if "xray" in p["comm"].lower() or "xray-linux" in p["args"].lower()]
            xp = xray_procs[0] if xray_procs else None
            items.append(
                {
                    "name": "xray",
                    "mode": "child-of-x-ui",
                    "installed": True,
                    "active": xp is not None,
                    "state": "active" if xp else "inactive",
                    "sub_state": "running" if xp else "dead",
                    "pid": xp["pid"] if xp else 0,
                    "rss_mb": xp["rss_mb"] if xp else 0.0,
                    "uptime_sec": xp["uptime_sec"] if xp else 0,
                    "can_restart": True,
                    "restart_target": "x-ui",
                    "note": "由 x-ui 托管的子进程；重启将联动重启 x-ui",
                }
            )

    ok_count = sum(1 for i in items if i["active"])
    total_count = sum(1 for i in items if i["installed"])
    result = {"ts": int(now), "ok_count": ok_count, "total_count": total_count, "services": items}
    with _CACHE_LOCK:
        _CACHE_TS = now
        _CACHE_DATA = result
    return result


def get_service_logs(cfg: dict, service: str, lines: int = 80) -> dict:
    unit = "x-ui" if service == "xray" else service
    helper = cfg.get("helper_path", "/opt/liteops/liteops/helper.py")
    n = max(10, min(120, int(lines)))
    try:
        r = subprocess.run(["sudo", "-n", "/usr/bin/python3", "-B", helper, "service-logs", unit, str(n)], capture_output=True, text=True, timeout=15)
        if r.returncode != 0:
            return {"ok": False, "error": r.stderr.strip() or r.stdout.strip() or "读取日志失败"}
        return json.loads(r.stdout)
    except Exception as e:
        return {"ok": False, "error": str(e)}
