#!/usr/bin/env python3
"""
Pre-publish privacy and secret hygiene scanner for LiteOps.
Scans all text files in the repository for:
  1. Private keys (PEM headers)
  2. Real password hashes (scrypt$...)
  3. Non-documentation public IPv4 addresses (outside RFC 5737 / RFC 1918 / loopback / Cloudflare example IPs)
  4. Optional extra forbidden literals passed via --deny-file or LITEOPS_DENY_PATTERNS (comma-separated env var)
Exits 0 if clean, 1 if any findings exist.
"""
import argparse
import ipaddress
import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv"}
TEXT_EXTS = {
    ".py", ".js", ".css", ".html", ".json", ".md", ".sh", ".service", ".timer",
    ".conf", ".example", ".yml", ".yaml", ".txt", ".svg", ".gitignore", "",
}

PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
SCRYPT_HASH_RE = re.compile(r"scrypt\$[A-Za-z0-9+/=]{12,}\$[A-Za-z0-9+/=]{20,}")
IPV4_RE = re.compile(r"(?<![/.])\b(\d{1,3}(?:\.\d{1,3}){3})\b(?![/.])")

# Public example / DNS / Cloudflare WARP Anycast documentation IPs explicitly permitted
ALLOWED_PUBLIC_IPS = {
    "1.1.1.1",
    "1.0.0.1",
    "8.8.8.8",
    "8.8.4.4",
    "223.5.5.5",
    "119.29.29.29",
    "162.159.192.1",
    "162.159.192.5",
    "162.159.195.1",
    "188.114.96.1",
    "188.114.97.1",
    "188.114.98.1",
    "188.114.99.1",
}


def is_safe_ip(ip_str: str) -> bool:
    if ip_str in ALLOWED_PUBLIC_IPS:
        return True
    try:
        ip = ipaddress.IPv4Address(ip_str)
    except ValueError:
        return True  # Not a valid IPv4 (e.g., version string)
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_reserved or ip.is_multicast:
        return True
    # RFC 5737 TEST-NET-1/2/3
    for net in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24"):
        if ip in ipaddress.IPv4Network(net):
            return True
    return False


def main() -> None:
    ap = argparse.ArgumentParser(description="LiteOps privacy & secret scanner")
    ap.add_argument("--deny-file", default="", help="Optional file with one forbidden literal per line")
    args = ap.parse_args()

    extra_literals: list[str] = []
    env_raw = os.environ.get("LITEOPS_DENY_PATTERNS", "").strip()
    if env_raw:
        extra_literals.extend([x.strip() for x in env_raw.split(",") if x.strip()])
    if args.deny_file and os.path.isfile(args.deny_file):
        with open(args.deny_file, "r", encoding="utf-8") as f:
            extra_literals.extend([ln.strip() for ln in f if ln.strip() and not ln.startswith("#")])

    findings: list[str] = []
    scanned = 0

    for root, dirs, files in os.walk(REPO_ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fname in files:
            full = os.path.join(root, fname)
            rel = os.path.relpath(full, REPO_ROOT).replace("\\", "/")
            ext = os.path.splitext(fname)[1].lower()
            if ext not in TEXT_EXTS:
                continue
            try:
                with open(full, "rb") as fb:
                    raw = fb.read()
                if b"\x00" in raw[:2048]:
                    continue
                text = raw.decode("utf-8", errors="replace")
            except OSError:
                continue

            scanned += 1
            for lineno, line in enumerate(text.splitlines(), 1):
                if PRIVATE_KEY_RE.search(line):
                    findings.append(f"{rel}:{lineno}: private key block detected")
                if SCRYPT_HASH_RE.search(line) and not rel.startswith("tests/"):
                    findings.append(f"{rel}:{lineno}: scrypt password hash literal detected")
                for m in IPV4_RE.finditer(line):
                    ip_s = m.group(1)
                    if not is_safe_ip(ip_s):
                        findings.append(f"{rel}:{lineno}: non-RFC5737 public IPv4 '{ip_s}'")
                for lit in extra_literals:
                    if lit.lower() in line.lower():
                        findings.append(f"{rel}:{lineno}: forbidden literal matched ({lit[:3]}***)")

    if findings:
        print(f"[FAIL] Privacy scan found {len(findings)} issue(s) across {scanned} files:")
        for item in findings:
            print("  -", item)
        sys.exit(1)
    print(f"[PASS] Privacy scan clean ({scanned} text files checked, 0 leaks).")


if __name__ == "__main__":
    main()
