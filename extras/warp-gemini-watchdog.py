#!/usr/bin/env python3
"""
LiteOps Companion: WARP Gemini Self-Healing Watchdog
Checks Gemini region eligibility through a local Wireproxy SOCKS5 sidecar.
If the egress is mislocated to a restricted region (e.g. CHN/HKG) or unreachable,
rotates the Cloudflare WARP WireGuard Endpoint until a clean Gemini-supported
region (e.g. JPN/USA/SGP) is restored.

Design invariants:
  - Pure Python 3 standard library + curl + systemctl (zero pip deps)
  - Never removes IPv6 from proxy.conf (only replaces the `Endpoint = ...` line)
  - Uses flock anti-reentrancy lock so overlapping runs exit safely
  - Automatically restores the original proxy.conf if all candidates fail
"""
import argparse
import datetime
import os
import re
import subprocess
import sys
import time

try:
    import fcntl
except ImportError:  # pragma: no cover - Linux only
    fcntl = None

DEFAULT_CONF = os.environ.get("WARP_PROXY_CONF", "/etc/wireguard/proxy.conf")
DEFAULT_LOCK = os.environ.get("WARP_LOCK_FILE", "/tmp/warp-gemini-watchdog.lock")
DEFAULT_LOG = os.environ.get("WARP_LOG_FILE", "/var/log/warp-gemini-watchdog.log")
DEFAULT_PROXY = os.environ.get("WARP_SOCKS_ADDR", "127.0.0.1:40000")
DEFAULT_SERVICE = os.environ.get("WARP_SERVICE_NAME", "wireproxy")

DEFAULT_BLOCKED = {"CHN", "HKG", "MAC", "RUS", "BLR", "IRN", "PRK", "SYR", "CUB", ""}

DEFAULT_ENDPOINTS = [
    "162.159.192.1:2408",
    "162.159.192.5:2408",
    "162.159.195.1:2408",
    "162.159.192.1:4500",
    "162.159.192.5:1701",
    "162.159.195.1:500",
    "188.114.96.1:2408",
    "188.114.97.1:2408",
    "188.114.98.1:2408",
    "188.114.99.1:2408",
    "engage.cloudflareclient.com:2408",
]


def ts() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def trim_log(log_file: str, max_bytes: int = 200 * 1024, keep_lines: int = 200) -> None:
    try:
        if log_file and os.path.exists(log_file) and os.path.getsize(log_file) > max_bytes:
            with open(log_file, "r", encoding="utf-8", errors="replace") as f:
                tail = f.readlines()[-keep_lines:]
            with open(log_file, "w", encoding="utf-8") as f:
                f.writelines(tail)
    except OSError:
        pass


def get_current_endpoint(conf_text: str) -> str:
    m = re.search(r"^Endpoint\s*=\s*(\S+)", conf_text, flags=re.M)
    return m.group(1) if m else ""


def replace_endpoint(conf_text: str, new_endpoint: str) -> str:
    """Replace only the `Endpoint = ...` line while preserving IPv6 and all other directives."""
    updated, count = re.subn(
        r"^Endpoint\s*=.*$",
        f"Endpoint = {new_endpoint}",
        conf_text,
        count=1,
        flags=re.M,
    )
    if count == 0:
        raise ValueError("No 'Endpoint = ...' line found in proxy.conf")
    return updated


def parse_csv_list(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def probe_gemini(proxy: str, retries: int = 2) -> tuple[bool, str, str, str]:
    last_err = ""
    for _ in range(retries):
        try:
            tr = subprocess.check_output(
                [
                    "curl", "-s", "--max-time", "8",
                    "--socks5-hostname", proxy,
                    "https://www.cloudflare.com/cdn-cgi/trace",
                ],
                stderr=subprocess.DEVNULL,
            ).decode("utf-8", "replace")
            kv = dict(line.split("=", 1) for line in tr.splitlines() if "=" in line)
            ip = kv.get("ip", "")
            warp = kv.get("warp", "")
            if warp != "on":
                last_err = f"warp={warp}"
                time.sleep(1)
                continue

            html = subprocess.check_output(
                [
                    "curl", "-sL", "--max-time", "10",
                    "--socks5-hostname", proxy,
                    "-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                    "https://gemini.google.com/app",
                ],
                stderr=subprocess.DEVNULL,
            ).decode("utf-8", "replace")
            m = re.findall(r',2,1,200,"([A-Z]{2,3})"', html)
            cc = m[0] if m else ""
            if cc:
                return True, ip, cc, ""
            last_err = "no_cc_in_html"
        except Exception as exc:
            last_err = str(exc)
        time.sleep(1.5)
    return False, "", "", last_err


def apply_endpoint(conf_path: str, service_name: str, orig_conf: str, ep: str) -> None:
    new_conf = replace_endpoint(orig_conf, ep)
    with open(conf_path, "w", encoding="utf-8") as f:
        f.write(new_conf)
    subprocess.check_call(["systemctl", "restart", service_name])
    time.sleep(2.5)


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Cloudflare WARP Gemini region self-healing watchdog")
    ap.add_argument("--conf", default=DEFAULT_CONF, help="Path to wireproxy config (default: /etc/wireguard/proxy.conf)")
    ap.add_argument("--proxy", default=DEFAULT_PROXY, help="Local Wireproxy SOCKS5 address (default: 127.0.0.1:40000)")
    ap.add_argument("--service", default=DEFAULT_SERVICE, help="Systemd service name (default: wireproxy)")
    ap.add_argument("--log", default=DEFAULT_LOG, help="Log file path to auto-trim (default: /var/log/warp-gemini-watchdog.log)")
    ap.add_argument("--lock", default=DEFAULT_LOCK, help="Lock file path (default: /tmp/warp-gemini-watchdog.lock)")
    ap.add_argument("--endpoints", default=os.environ.get("WARP_ENDPOINTS", ""), help="Comma-separated WARP endpoints override")
    ap.add_argument("--blocked", default=os.environ.get("WARP_BLOCKED_REGIONS", ""), help="Comma-separated blocked ISO-3166 alpha-3 codes")
    ap.add_argument("--dry-run", action="store_true", help="Probe current Gemini region without rotating endpoints")
    return ap


def main() -> int:
    args = build_arg_parser().parse_args()
    endpoints = parse_csv_list(args.endpoints) if args.endpoints.strip() else list(DEFAULT_ENDPOINTS)
    blocked = (set(parse_csv_list(args.blocked.upper())) | {""}) if args.blocked.strip() else set(DEFAULT_BLOCKED)

    trim_log(args.log)
    lock_fd = open(args.lock, "w", encoding="utf-8")
    if fcntl is not None:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"[{ts()}] SKIP: another watchdog instance is running")
            return 0

    if not os.path.isfile(args.conf):
        print(f"[{ts()}] ERROR: wireproxy config not found: {args.conf}")
        return 1

    # Ensure wireproxy service is active
    rc = subprocess.call(["systemctl", "is-active", "--quiet", args.service])
    if rc != 0:
        if args.dry_run:
            print(f"[{ts()}] WARN: {args.service} is inactive (dry-run)")
            return 1
        print(f"[{ts()}] WARN: {args.service} inactive, restarting...")
        subprocess.call(["systemctl", "restart", args.service])
        time.sleep(2.5)

    with open(args.conf, "r", encoding="utf-8") as f:
        orig_conf = f.read()
    cur_ep = get_current_endpoint(orig_conf)

    ok, ip, cc, err = probe_gemini(args.proxy, retries=2)
    if ok and cc not in blocked:
        print(f"[{ts()}] OK: ep={cur_ep} ip={ip} gemini_cc={cc}")
        return 0

    if args.dry_run:
        print(f"[{ts()}] UNHEALTHY (dry-run): ep={cur_ep} ip={ip} cc={cc!r} err={err!r}")
        return 1

    print(f"[{ts()}] ALERT: Gemini unhealthy (ep={cur_ep} ip={ip} cc={cc!r} err={err!r}), rotating WARP endpoint...")

    ordered = [e for e in endpoints if e != cur_ep] + ([cur_ep] if cur_ep else [])
    for ep in ordered:
        try:
            apply_endpoint(args.conf, args.service, orig_conf, ep)
            ok2, ip2, cc2, err2 = probe_gemini(args.proxy, retries=1)
            print(f"[{ts()}] TRY: ep={ep} -> ok={ok2} ip={ip2} cc={cc2!r} err={err2!r}")
            if ok2 and cc2 not in blocked:
                print(f"[{ts()}] HEALED: switched {cur_ep} -> {ep} (ip={ip2}, gemini_cc={cc2})")
                return 0
        except Exception as exc:
            print(f"[{ts()}] TRY_ERR: ep={ep} -> {exc}")

    # All candidates failed: restore original config so we never leave a broken state
    print(f"[{ts()}] FAIL: no clean endpoint found, restoring {cur_ep}")
    with open(args.conf, "w", encoding="utf-8") as f:
        f.write(orig_conf)
    subprocess.call(["systemctl", "restart", args.service])
    return 1


if __name__ == "__main__":
    sys.exit(main())
