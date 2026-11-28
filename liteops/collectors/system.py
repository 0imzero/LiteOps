"""System vitals collector (pure /proc reads) and full server info inspector."""
import os
import platform
import re
import shutil
import socket
import subprocess
import threading
import time
from typing import Optional

_LOCK = threading.Lock()
_PREV_CPU: Optional[tuple[float, list[int]]] = None
_PREV_NET: Optional[tuple[float, str, int, int]] = None
_LAST_CPU_PCT: dict = {"total_pct": 0.0, "user_pct": 0.0, "sys_pct": 0.0, "iowait_pct": 0.0, "steal_pct": 0.0}
_LAST_NET_BPS: tuple[float, float] = (0.0, 0.0)
_PRIMARY_IP: Optional[str] = None


def _detect_primary_ip() -> str:
    global _PRIMARY_IP
    if _PRIMARY_IP is not None:
        return _PRIMARY_IP
    ip = ""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        try:
            s.connect(("1.1.1.1", 80))
            ip = s.getsockname()[0]
        finally:
            s.close()
    except OSError:
        ip = ""
    _PRIMARY_IP = ip
    return ip


def _read_proc_stat() -> list[int]:
    with open("/proc/stat", "r", encoding="utf-8") as f:
        line = f.readline()
    vals = [int(x) for x in line.split()[1:9]]
    while len(vals) < 8:
        vals.append(0)
    return vals


def _read_net_dev() -> tuple[str, int, int]:
    best_iface, best_rx, best_tx, best_sum = "eth0", 0, 0, -1
    with open("/proc/net/dev", "r", encoding="utf-8") as f:
        lines = f.readlines()[2:]
    for line in lines:
        if ":" not in line:
            continue
        iface, rest = line.split(":", 1)
        iface = iface.strip()
        if iface == "lo" or iface.startswith(("docker", "veth", "br-")):
            continue
        cols = rest.split()
        if len(cols) < 10:
            continue
        rx, tx = int(cols[0]), int(cols[8])
        if rx + tx > best_sum:
            best_sum = rx + tx
            best_iface, best_rx, best_tx = iface, rx, tx
    return best_iface, best_rx, best_tx


def _sample_cpu_and_net() -> tuple[dict, dict]:
    global _PREV_CPU, _PREV_NET, _LAST_CPU_PCT, _LAST_NET_BPS
    now = time.monotonic()
    cpu_now = _read_proc_stat()
    iface, rx_now, tx_now = _read_net_dev()

    with _LOCK:
        need_sleep = _PREV_CPU is None or (now - _PREV_CPU[0]) > 30.0
        if need_sleep:
            _PREV_CPU = (now, cpu_now)
            _PREV_NET = (now, iface, rx_now, tx_now)

    if need_sleep:
        time.sleep(0.18)
        now = time.monotonic()
        cpu_now = _read_proc_stat()
        iface, rx_now, tx_now = _read_net_dev()

    with _LOCK:
        prev_ts, prev_cpu = _PREV_CPU  # type: ignore[misc]
        deltas = [max(0, cpu_now[i] - prev_cpu[i]) for i in range(8)]
        total_d = sum(deltas)
        if total_d > 0:
            user_d = deltas[0] + deltas[1]
            sys_d = deltas[2] + deltas[5] + deltas[6]
            idle_d, iowait_d, steal_d = deltas[3], deltas[4], deltas[7]
            busy_d = total_d - idle_d - iowait_d
            _LAST_CPU_PCT = {
                "total_pct": round(max(0.0, busy_d * 100.0 / total_d), 1),
                "user_pct": round(user_d * 100.0 / total_d, 1),
                "sys_pct": round(sys_d * 100.0 / total_d, 1),
                "iowait_pct": round(iowait_d * 100.0 / total_d, 1),
                "steal_pct": round(steal_d * 100.0 / total_d, 1),
            }
        _PREV_CPU = (now, cpu_now)

        net_ts, net_iface, prev_rx, prev_tx = _PREV_NET  # type: ignore[misc]
        ndt = max(0.05, now - net_ts)
        if net_iface == iface and rx_now >= prev_rx and tx_now >= prev_tx:
            _LAST_NET_BPS = (round((rx_now - prev_rx) / ndt, 1), round((tx_now - prev_tx) / ndt, 1))
        _PREV_NET = (now, iface, rx_now, tx_now)

        return dict(_LAST_CPU_PCT), {
            "iface": iface,
            "rx_bps": _LAST_NET_BPS[0],
            "tx_bps": _LAST_NET_BPS[1],
            "rx_total_gb": round(rx_now / (1024 ** 3), 2),
            "tx_total_gb": round(tx_now / (1024 ** 3), 2),
        }


def _read_meminfo() -> dict:
    kv: dict[str, int] = {}
    with open("/proc/meminfo", "r", encoding="utf-8") as f:
        for line in f:
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            parts = v.strip().split()
            if parts:
                kv[k] = int(parts[0])
    total_k = kv.get("MemTotal", 0)
    avail_k = kv.get("MemAvailable", kv.get("MemFree", 0))
    free_k = kv.get("MemFree", 0)
    buffers_k = kv.get("Buffers", 0)
    cached_k = kv.get("Cached", 0) + kv.get("SReclaimable", 0)
    used_k = max(0, total_k - avail_k)
    swap_total_k = kv.get("SwapTotal", 0)
    swap_used_k = max(0, swap_total_k - kv.get("SwapFree", 0))
    return {
        "total_mb": round(total_k / 1024.0, 1),
        "used_mb": round(used_k / 1024.0, 1),
        "available_mb": round(avail_k / 1024.0, 1),
        "free_mb": round(free_k / 1024.0, 1),
        "buff_cache_mb": round((buffers_k + cached_k) / 1024.0, 1),
        "used_pct": round(used_k * 100.0 / total_k, 1) if total_k else 0.0,
        "swap_total_mb": round(swap_total_k / 1024.0, 1),
        "swap_used_mb": round(swap_used_k / 1024.0, 1),
        "swap_pct": round(swap_used_k * 100.0 / swap_total_k, 1) if swap_total_k else 0.0,
    }


def _read_disk(path: str = "/") -> dict:
    st = os.statvfs(path)
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    used = total - (st.f_bfree * st.f_frsize)
    inode_total = st.f_files
    inode_used = inode_total - st.f_ffree
    return {
        "mount": path,
        "total_gb": round(total / (1024 ** 3), 2),
        "used_gb": round(used / (1024 ** 3), 2),
        "free_gb": round(free / (1024 ** 3), 2),
        "used_pct": round(used * 100.0 / total, 1) if total else 0.0,
        "inode_pct": round(inode_used * 100.0 / inode_total, 1) if inode_total else 0.0,
    }


def _read_text(path: str, default: str = "") -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return default


def get_live_metrics(thresholds: Optional[dict] = None) -> dict:
    th = thresholds or {}
    cpu, net = _sample_cpu_and_net()
    mem = _read_meminfo()
    disk = _read_disk("/")

    load_raw = _read_text("/proc/loadavg", "0 0 0").split()
    load = [float(load_raw[i]) if i < len(load_raw) else 0.0 for i in range(3)]
    uptime_raw = _read_text("/proc/uptime", "0").split()
    uptime_sec = int(float(uptime_raw[0])) if uptime_raw else 0
    bbr = _read_text("/proc/sys/net/ipv4/tcp_congestion_control", "unknown")

    alerts = []
    min_avail_mb = float(th.get("min_mem_avail_mb", 120))
    max_disk_pct = float(th.get("max_disk_pct", 85))
    max_swap_pct = float(th.get("max_swap_pct", 60))
    max_load1 = float(th.get("max_load1", 2.0))

    if mem["available_mb"] < min_avail_mb:
        alerts.append({"level": "critical", "code": "low_mem", "message": f"可用内存偏低：{mem['available_mb']} MiB（阈值 {min_avail_mb} MiB）"})
    if mem["swap_total_mb"] > 0 and mem["swap_pct"] > max_swap_pct:
        alerts.append({"level": "warn", "code": "high_swap", "message": f"Swap 使用偏高：{mem['swap_pct']}%"})
    if disk["used_pct"] > max_disk_pct:
        alerts.append({"level": "critical", "code": "high_disk", "message": f"根分区磁盘使用率 {disk['used_pct']}%（剩余 {disk['free_gb']} GB）"})
    if load[0] > max_load1:
        alerts.append({"level": "warn", "code": "high_load", "message": f"1 分钟负载偏高：{load[0]:.2f}"})
    if cpu["steal_pct"] >= 15.0:
        alerts.append({"level": "warn", "code": "cpu_steal", "message": f"宿主机 CPU Steal 偏高：{cpu['steal_pct']}%"})

    return {
        "ts": int(time.time()),
        "hostname": socket.gethostname(),
        "public_hint": _detect_primary_ip(),
        "uptime_sec": uptime_sec,
        "bbr": bbr,
        "cpu": cpu,
        "load": load,
        "memory": mem,
        "disk": disk,
        "network": net,
        "alerts": alerts,
    }


def _run_quick(argv: list[str], timeout: int = 8) -> str:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return (r.stdout or r.stderr or "").strip()
    except Exception:
        return ""


_INFO_LOCK = threading.Lock()
_INFO_TS = 0.0
_INFO_CACHE: dict = {}


def get_server_info(force: bool = False) -> dict:
    global _INFO_TS, _INFO_CACHE
    now = time.time()
    with _INFO_LOCK:
        if not force and _INFO_CACHE and (now - _INFO_TS) < 5.0:
            return _INFO_CACHE

    os_pretty = platform.platform()
    for line in _read_text("/etc/os-release").splitlines():
        if line.startswith("PRETTY_NAME="):
            os_pretty = line.split("=", 1)[1].strip().strip('"')
            break

    cpu_model, cpu_mhz, cpu_cores = "Unknown", "", os.cpu_count() or 1
    for line in _read_text("/proc/cpuinfo").splitlines():
        if line.startswith("model name") and cpu_model == "Unknown":
            cpu_model = line.split(":", 1)[1].strip()
        elif line.startswith("cpu MHz") and not cpu_mhz:
            try:
                cpu_mhz = f"{float(line.split(':', 1)[1].strip()):.0f} MHz"
            except ValueError:
                pass

    virt = _run_quick(["systemd-detect-virt"]) or "unknown"
    tz = _read_text("/etc/timezone") or time.tzname[0]

    ifaces = []
    for line in _run_quick(["ip", "-br", "addr"]).splitlines():
        parts = line.split()
        if len(parts) >= 2:
            ifaces.append({"name": parts[0], "state": parts[1], "addrs": parts[2:]})

    routes = [l.strip() for l in _run_quick(["ip", "route"]).splitlines() if l.strip()][:12]
    dns_servers = [line.split()[1] for line in _read_text("/etc/resolv.conf").splitlines() if line.strip().startswith("nameserver") and len(line.split()) >= 2]

    sysctl_keys = [
        ("net.ipv4.tcp_congestion_control", "/proc/sys/net/ipv4/tcp_congestion_control"),
        ("net.core.default_qdisc", "/proc/sys/net/core/default_qdisc"),
        ("net.ipv4.ip_forward", "/proc/sys/net/ipv4/ip_forward"),
        ("vm.swappiness", "/proc/sys/vm/swappiness"),
        ("fs.file-max", "/proc/sys/fs/file-max"),
    ]
    sysctls = [{"key": k, "value": _read_text(p, "n/a")} for k, p in sysctl_keys]

    filesystems = []
    for line in _run_quick(["df", "-PT", "-x", "tmpfs", "-x", "devtmpfs", "-x", "squashfs"]).splitlines()[1:]:
        p = line.split()
        if len(p) >= 7:
            filesystems.append({"device": p[0], "fstype": p[1], "size_mb": round(int(p[2]) / 1024.0, 1), "used_mb": round(int(p[3]) / 1024.0, 1), "avail_mb": round(int(p[4]) / 1024.0, 1), "use_pct": p[5], "mount": p[6]})

    procs = []
    for line in _run_quick(["ps", "-eo", "pid,ppid,user,%cpu,%mem,rss,etime,comm,args", "--no-headers", "--sort=-rss"]).splitlines()[:25]:
        m = re.match(r"^\s*(\d+)\s+(\d+)\s+(\S+)\s+([\d.]+)\s+([\d.]+)\s+(\d+)\s+(\S+)\s+(\S+)\s+(.*)$", line)
        if not m:
            continue
        cmd_str = re.sub(r"(password\S*|token=\S+)", "[REDACTED]", m.group(9).strip(), flags=re.I)
        procs.append({"pid": int(m.group(1)), "ppid": int(m.group(2)), "user": m.group(3), "cpu_pct": float(m.group(4)), "mem_pct": float(m.group(5)), "rss_mb": round(int(m.group(6)) / 1024.0, 1), "etime": m.group(7), "comm": m.group(8), "cmd": cmd_str[:160]})

    tools = {
        "python3": platform.python_version(),
        "nginx": _run_quick(["nginx", "-v"]).replace("nginx version: ", "") if shutil.which("nginx") else "not installed",
        "openssl": _run_quick(["openssl", "version"]).split(" (")[0] if shutil.which("openssl") else "not installed",
        "curl": (_run_quick(["curl", "--version"]).splitlines() or [""])[0].split(" (")[0] if shutil.which("curl") else "not installed",
    }
    if shutil.which("wireproxy"):
        tools["wireproxy"] = (_run_quick(["wireproxy", "-v"]).splitlines() or ["installed"])[0]
    if os.path.exists("/usr/local/x-ui/bin/xray-linux-amd64"):
        tools["xray"] = (_run_quick(["/usr/local/x-ui/bin/xray-linux-amd64", "version"]).splitlines() or ["installed"])[0]

    result = {
        "ts": int(time.time()),
        "hostname": socket.gethostname(),
        "os": os_pretty,
        "kernel": platform.release(),
        "arch": platform.machine(),
        "virt": virt,
        "timezone": tz,
        "cpu_model": cpu_model,
        "cpu_cores": cpu_cores,
        "cpu_mhz": cpu_mhz,
        "interfaces": ifaces,
        "routes": routes,
        "dns": dns_servers,
        "sysctls": sysctls,
        "filesystems": filesystems,
        "tools": tools,
        "processes": procs[:18],
    }
    with _INFO_LOCK:
        _INFO_TS = time.time()
        _INFO_CACHE = result
    return result
