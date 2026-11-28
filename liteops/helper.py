#!/usr/bin/env python3
"""
Privileged fixed-command helper for LiteOps.
Owned by root:root (0755) and invoked strictly via scoped sudoers entry.
Reads allowlists and paths from /etc/liteops/config.json (never trusts arbitrary user paths).
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import time

try:
    import grp
    import pwd
except ImportError:
    grp = None
    pwd = None

# Add parent directory so liteops.config can be imported when executed directly
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(_THIS_DIR)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from liteops.config import load_config

DEFAULT_CONFIG_PATH = "/etc/liteops/config.json"

DENY_EXACT = {
    "/etc/shadow",
    "/etc/shadow-",
    "/etc/gshadow",
    "/etc/gshadow-",
    "/etc/sudoers",
    "/etc/x-ui/x-ui.db",
    "/etc/liteops/config.json",
}

DENY_PREFIXES = (
    "/proc/",
    "/sys/",
    "/dev/",
    "/root/.ssh/",
    "/etc/ssh/ssh_host_",
    "/etc/ssl/private/",
    "/etc/x-ui/",
    "/etc/liteops/",
)

DENY_BASENAME_RE = re.compile(
    r"(privkey\.pem|\.key$|id_rsa|id_ed25519|id_ecdsa|authorized_keys|shadow|gshadow|\.p12$|\.pfx$)",
    re.I,
)

REDACT_LINE_RE = re.compile(
    r"^(\s*(?:PrivateKey|PresharedKey|Password|password_hash|Secret|ApiKey|Token)\s*[:=]\s*)(.+)$",
    re.I,
)

LOG_REDACT_RE = re.compile(
    r"(PrivateKey\s*=\s*\S+|Bearer\s+\S+|password_hash\"\s*:\s*\"[^\"]+\")",
    re.I,
)


def out_json(obj: dict, code: int = 0) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))
    sys.stdout.flush()
    sys.exit(code)


def _allowed_services(cfg: dict) -> set[str]:
    names = {s["name"] for s in cfg.get("services", []) if isinstance(s, dict) and s.get("name")}
    wsvc = (cfg.get("warp") or {}).get("service_name")
    if wsvc:
        names.add(wsvc)
    # Never allow restarting ssh/sshd remotely
    names.discard("ssh")
    names.discard("sshd")
    return names


def _clash_profile_map(cfg: dict) -> dict[str, str]:
    out = {}
    for p in (cfg.get("clash_editor") or {}).get("profiles", []):
        if isinstance(p, dict) and p.get("id") and p.get("path"):
            out[str(p["id"])] = str(p["path"])
    return out


def is_denied_file(real_path: str, cfg: dict) -> bool:
    if real_path in DENY_EXACT:
        return True
    xui_db = (cfg.get("xui") or {}).get("db_path")
    if xui_db and real_path == os.path.realpath(xui_db):
        return True
    for pref in DENY_PREFIXES:
        if real_path.startswith(pref):
            return True
    if DENY_BASENAME_RE.search(os.path.basename(real_path)):
        return True
    return False


def cmd_xui_read(cfg: dict) -> None:
    xui_db = (cfg.get("xui") or {}).get("db_path", "/etc/x-ui/x-ui.db")
    if not os.path.exists(xui_db):
        out_json({"ok": False, "error": f"3X-UI database not found: {xui_db}"}, 1)
    con = sqlite3.connect(f"file:{xui_db}?mode=ro", uri=True, timeout=2.0)
    con.row_factory = sqlite3.Row
    try:
        cur = con.cursor()
        inbounds = []
        limit_ip_map: dict[str, int] = {}
        expiry_map: dict[str, int] = {}
        reset_map: dict[str, int] = {}

        for row in cur.execute("SELECT id, remark, protocol, port, enable, up, down, settings FROM inbounds"):
            inbounds.append(
                {
                    "id": row["id"],
                    "remark": row["remark"],
                    "protocol": row["protocol"],
                    "port": row["port"],
                    "enable": bool(row["enable"]),
                    "up": int(row["up"] or 0),
                    "down": int(row["down"] or 0),
                }
            )
            try:
                settings = json.loads(row["settings"] or "{}")
                for c in settings.get("clients", []):
                    em = c.get("email")
                    if not em:
                        continue
                    if c.get("limitIp") is not None:
                        limit_ip_map[em] = int(c.get("limitIp") or 0)
                    if c.get("expiryTime"):
                        expiry_map[em] = int(c.get("expiryTime"))
                    if c.get("reset") is not None:
                        reset_map[em] = int(c.get("reset") or 0)
            except Exception:
                pass

        cols = {r[1] for r in cur.execute("PRAGMA table_info(client_traffics)").fetchall()}
        has_reset_day = "reset_day" in cols
        has_last_online = "last_online" in cols
        select_cols = "id, inbound_id, enable, email, up, down, total, expiry_time, reset"
        if has_reset_day:
            select_cols += ", reset_day"
        if has_last_online:
            select_cols += ", last_online"

        default_reset = int((cfg.get("xui") or {}).get("default_reset_day", 1))
        traffics = []
        for row in cur.execute(f"SELECT {select_cols} FROM client_traffics"):
            em = row["email"]
            traffics.append(
                {
                    "id": row["id"],
                    "inbound_id": row["inbound_id"],
                    "enable": bool(row["enable"]),
                    "email": em,
                    "up": int(row["up"] or 0),
                    "down": int(row["down"] or 0),
                    "total": int(row["total"] or 0),
                    "expiry_time": int(row["expiry_time"] or expiry_map.get(em, 0)),
                    "reset": int(row["reset"] or reset_map.get(em, 0)),
                    "reset_day": int(row["reset_day"] or default_reset) if has_reset_day else default_reset,
                    "last_online": int(row["last_online"] or 0) if has_last_online else 0,
                    "limit_ip": limit_ip_map.get(em, 0),
                }
            )

        client_ips: dict[str, list] = {}
        try:
            for row in cur.execute("SELECT client_email, ips FROM inbound_client_ips"):
                try:
                    parsed = json.loads(row["ips"] or "[]")
                    if isinstance(parsed, list):
                        client_ips[row["client_email"]] = parsed
                except Exception:
                    pass
        except Exception:
            pass

        out_json({"ok": True, "ts": int(time.time()), "inbounds": inbounds, "traffics": traffics, "client_ips": client_ips})
    finally:
        con.close()


def cmd_restart_service(cfg: dict, unit: str) -> None:
    if unit not in _allowed_services(cfg):
        out_json({"ok": False, "error": f"service '{unit}' not in configured allowlist"}, 2)

    logs = []
    if unit == "nginx":
        t = subprocess.run(["nginx", "-t"], capture_output=True, text=True, timeout=10)
        logs.append((t.stdout + t.stderr).strip())
        if t.returncode != 0:
            out_json({"ok": False, "error": "nginx -t failed, aborted reload", "output": "\n".join(logs)}, 1)
        r = subprocess.run(["systemctl", "reload-or-restart", "nginx"], capture_output=True, text=True, timeout=15)
        if r.returncode != 0:
            out_json({"ok": False, "error": r.stderr.strip() or "nginx reload failed", "output": "\n".join(logs)}, 1)
        time.sleep(1.1)
        chk = subprocess.run(["systemctl", "is-active", "nginx"], capture_output=True, text=True, timeout=5)
        active = chk.stdout.strip() == "active"
        logs.append(f"systemctl reload-or-restart nginx -> state={chk.stdout.strip()}")
        out_json({"ok": active, "service": unit, "output": "\n".join(x for x in logs if x)}, 0 if active else 1)

    r = subprocess.run(["systemctl", "restart", unit], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        out_json({"ok": False, "service": unit, "error": r.stderr.strip() or "restart failed"}, 1)
    time.sleep(2.0 if unit == (cfg.get("warp") or {}).get("service_name", "wireproxy") else 1.0)
    chk = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True, timeout=5)
    active = chk.stdout.strip() == "active"
    out_json(
        {"ok": active, "service": unit, "state": chk.stdout.strip(), "output": f"systemctl restart {unit} -> state={chk.stdout.strip()}"},
        0 if active else 1,
    )


def cmd_sync_sub(cfg: dict) -> None:
    script = (cfg.get("xui") or {}).get("sync_script", "")
    if not script or not os.path.isfile(script):
        out_json({"ok": False, "error": "未配置订阅同步脚本 (xui.sync_script)"}, 1)
    try:
        r = subprocess.run(["/bin/bash", script], capture_output=True, text=True, timeout=35)
    except subprocess.TimeoutExpired:
        out_json({"ok": False, "error": "同步脚本执行超时 (35s)"}, 1)
    time.sleep(1.1)
    out_json(
        {
            "ok": r.returncode == 0,
            "exit_code": r.returncode,
            "stdout": r.stdout.strip(),
            "stderr": r.stderr.strip(),
        },
        0 if r.returncode == 0 else 1,
    )


def cmd_warp_heal(cfg: dict) -> None:
    wcfg = cfg.get("warp") or {}
    script = wcfg.get("watchdog_script", "")
    log_file = wcfg.get("watchdog_log", "")
    if not script or not os.path.isfile(script):
        print("未配置 WARP 自愈脚本 (warp.watchdog_script)", file=sys.stderr)
        sys.exit(1)
    argv = ["/usr/bin/python3", script] if script.endswith(".py") else ["/bin/bash", script]
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines = []
    assert proc.stdout is not None
    for line in proc.stdout:
        lines.append(line)
        sys.stdout.write(line)
        sys.stdout.flush()
    rc = proc.wait(timeout=100)
    if lines and log_file:
        try:
            with open(log_file, "a", encoding="utf-8") as lf:
                lf.writelines(lines)
        except Exception:
            pass
    sys.exit(rc)


def cmd_service_logs(cfg: dict, unit: str, lines_str: str) -> None:
    if unit not in _allowed_services(cfg):
        out_json({"ok": False, "error": f"service '{unit}' not allowed"}, 2)
    try:
        n = max(10, min(120, int(lines_str)))
    except ValueError:
        n = 60
    r = subprocess.run(
        ["journalctl", "-u", unit, "-n", str(n), "--no-pager", "-o", "short-iso"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    sanitized = LOG_REDACT_RE.sub("[REDACTED]", r.stdout)
    out_json({"ok": r.returncode == 0, "service": unit, "lines": sanitized.splitlines()})


def validate_clash_yaml(content: str, require_ipv6_false: bool = True) -> tuple[bool, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if len(content.encode("utf-8")) > 512 * 1024:
        return False, ["配置文件体积超过 512 KB 上限"], warnings
    try:
        import yaml

        data = yaml.safe_load(content)
    except ImportError:
        warnings.append("系统未安装 python3-yaml，已跳过严格 YAML 解析")
        data = None
    except Exception as e:
        return False, [f"YAML 语法解析失败: {e}"], warnings

    if data is not None:
        if not isinstance(data, dict):
            return False, ["YAML 根节点必须为键值映射对象"], warnings
        if require_ipv6_false and data.get("ipv6") is not False:
            errors.append("校验未通过：配置要求保留 `ipv6: false`")
        if not isinstance(data.get("proxy-groups"), list) or not data.get("proxy-groups"):
            errors.append("结构校验未通过：缺少 `proxy-groups` 策略组")
        if not isinstance(data.get("rules"), list) or not data.get("rules"):
            errors.append("结构校验未通过：缺少 `rules` 分流规则列表")
    return len(errors) == 0, errors, warnings


def create_clash_backup(backup_dir: str, profile: str, src_path: str) -> str:
    os.makedirs(backup_dir, exist_ok=True)
    os.chmod(backup_dir, 0o755)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    bname = f"{profile}_{stamp}.yaml"
    dst = os.path.join(backup_dir, bname)
    shutil.copy2(src_path, dst)
    os.chmod(dst, 0o644)
    prefix = f"{profile}_"
    files = sorted([f for f in os.listdir(backup_dir) if f.startswith(prefix) and f.endswith(".yaml")], reverse=True)
    for old in files[10:]:
        try:
            os.remove(os.path.join(backup_dir, old))
        except OSError:
            pass
    return bname


def cmd_clash_write(cfg: dict, profile: str) -> None:
    pmap = _clash_profile_map(cfg)
    if profile not in pmap:
        out_json({"ok": False, "error": "unknown clash profile"}, 2)
    target = pmap[profile]
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
        content = payload["content"]
        expected_sha = payload.get("expected_sha256", "")
    except Exception as e:
        out_json({"ok": False, "error": f"invalid payload: {e}"}, 2)

    if not os.path.exists(target):
        out_json({"ok": False, "error": f"{target} not found"}, 1)

    with open(target, "rb") as f:
        cur_bytes = f.read()
    cur_sha = hashlib.sha256(cur_bytes).hexdigest()
    if expected_sha and expected_sha != cur_sha:
        out_json({"ok": False, "error": "文件已被其他操作修改（SHA256 冲突），请先刷新再保存", "current_sha256": cur_sha}, 3)

    ccfg = cfg.get("clash_editor") or {}
    valid, errs, warns = validate_clash_yaml(content, require_ipv6_false=bool(ccfg.get("require_ipv6_false", True)))
    if not valid:
        out_json({"ok": False, "error": "校验未通过", "validation_errors": errs, "warnings": warns}, 4)

    backup_dir = ccfg.get("backup_dir", "/var/lib/liteops/backups/clash")
    backup_name = create_clash_backup(backup_dir, profile, target)
    tmp_path = f"{target}.liteops.tmp"
    new_bytes = content.encode("utf-8")
    with open(tmp_path, "wb") as f:
        f.write(new_bytes)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp_path, 0o644)
    os.replace(tmp_path, target)
    out_json({"ok": True, "profile": profile, "sha256": hashlib.sha256(new_bytes).hexdigest(), "backup": backup_name, "warnings": warns})


def cmd_clash_rollback(cfg: dict, profile: str, backup_name: str) -> None:
    pmap = _clash_profile_map(cfg)
    if profile not in pmap:
        out_json({"ok": False, "error": "unknown clash profile"}, 2)
    if not re.match(rf"^{re.escape(profile)}_\d{{8}}_\d{{6}}\.yaml$", backup_name):
        out_json({"ok": False, "error": "invalid backup filename"}, 2)
    backup_dir = (cfg.get("clash_editor") or {}).get("backup_dir", "/var/lib/liteops/backups/clash")
    bpath = os.path.join(backup_dir, backup_name)
    if not os.path.isfile(bpath):
        out_json({"ok": False, "error": "backup file not found"}, 1)
    target = pmap[profile]
    pre_backup = create_clash_backup(backup_dir, profile, target)
    with open(bpath, "rb") as f:
        data = f.read()
    tmp_path = f"{target}.liteops.tmp"
    with open(tmp_path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp_path, 0o644)
    os.replace(tmp_path, target)
    out_json({"ok": True, "profile": profile, "restored_from": backup_name, "pre_rollback_backup": pre_backup, "sha256": hashlib.sha256(data).hexdigest()})


def cmd_security_snapshot(cfg: dict) -> None:
    ports = []
    ss_r = subprocess.run(["ss", "-tulnpH"], capture_output=True, text=True, timeout=6)
    for line in ss_r.stdout.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        proto = parts[0]
        local = parts[4]
        proc_info = " ".join(parts[6:]) if len(parts) > 6 else ""
        m_proc = re.search(r'"([^"]+)"', proc_info)
        proc_name = m_proc.group(1) if m_proc else ""
        if ":" not in local:
            continue
        addr, port_s = local.rsplit(":", 1)
        try:
            port_num = int(port_s)
        except ValueError:
            continue
        ports.append({"proto": proto, "addr": addr, "port": port_num, "process": proc_name})

    f2b = {"installed": False, "jails": [], "sshd_banned_now": 0, "sshd_banned_total": 0, "sshd_failed_now": 0, "banned_ips": []}
    if shutil.which("fail2ban-client"):
        f2b["installed"] = True
        r1 = subprocess.run(["fail2ban-client", "status"], capture_output=True, text=True, timeout=5)
        if r1.returncode == 0:
            m = re.search(r"Jail list:\s*(.*)", r1.stdout)
            if m:
                f2b["jails"] = [x.strip() for x in m.group(1).split(",") if x.strip()]
        if "sshd" in f2b["jails"]:
            r2 = subprocess.run(["fail2ban-client", "status", "sshd"], capture_output=True, text=True, timeout=5)
            if r2.returncode == 0:
                for key, pat in [
                    ("sshd_failed_now", r"Currently failed:\s*(\d+)"),
                    ("sshd_banned_now", r"Currently banned:\s*(\d+)"),
                    ("sshd_banned_total", r"Total banned:\s*(\d+)"),
                ]:
                    mm = re.search(pat, r2.stdout)
                    if mm:
                        f2b[key] = int(mm.group(1))
                mb = re.search(r"Banned IP list:\s*(.*)", r2.stdout)
                if mb and mb.group(1).strip():
                    f2b["banned_ips"] = mb.group(1).strip().split()[:50]

    ssh_failed_24h = 0
    jr = subprocess.run(
        ["journalctl", "-u", "ssh", "-u", "sshd", "--since", "24 hours ago", "--no-pager", "-q"],
        capture_output=True,
        text=True,
        timeout=8,
    )
    for line in jr.stdout.splitlines():
        if "Failed password" in line or "Invalid user" in line or "authentication failure" in line:
            ssh_failed_24h += 1

    cert_path = (cfg.get("security") or {}).get("cert_path", "")
    cert = {"path": cert_path, "configured": bool(cert_path), "ok": False, "issuer": "", "not_before": "", "not_after": "", "days_left": None, "hours_left": None, "short_lived": False, "warn": False, "error": ""}
    if cert_path and os.path.exists(cert_path):
        cr = subprocess.run(["openssl", "x509", "-in", cert_path, "-noout", "-issuer", "-dates"], capture_output=True, text=True, timeout=5)
        if cr.returncode == 0:
            nb_dt = None
            na_dt = None
            for line in cr.stdout.splitlines():
                if line.startswith("issuer="):
                    cert["issuer"] = line.split("=", 1)[1].strip()
                elif line.startswith("notBefore="):
                    s = line.split("=", 1)[1].strip()
                    cert["not_before"] = s
                    nb_dt = datetime.datetime.strptime(s, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=datetime.timezone.utc)
                elif line.startswith("notAfter="):
                    s = line.split("=", 1)[1].strip()
                    cert["not_after"] = s
                    na_dt = datetime.datetime.strptime(s, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=datetime.timezone.utc)
            if na_dt:
                now_utc = datetime.datetime.now(datetime.timezone.utc)
                rem = (na_dt - now_utc).total_seconds()
                cert["hours_left"] = round(rem / 3600.0, 1)
                cert["days_left"] = round(rem / 86400.0, 1)
                total_days = ((na_dt - nb_dt).total_seconds() / 86400.0) if nb_dt else 90.0
                short_lived = total_days <= 10.0
                cert["short_lived"] = short_lived
                cert["warn"] = (rem < 48 * 3600) if short_lived else (rem < 14 * 86400)
                cert["ok"] = rem > 0
        else:
            cert["error"] = cr.stderr.strip()

    out_json({"ok": True, "ports": ports, "fail2ban": f2b, "ssh_failed_24h": ssh_failed_24h, "cert": cert})


def cmd_file_list(cfg: dict, req_path: str) -> None:
    if not req_path or not req_path.startswith("/"):
        out_json({"ok": False, "error": "path must be absolute"}, 2)
    real = os.path.realpath(req_path)
    if not os.path.isdir(real):
        out_json({"ok": False, "error": "not a directory"}, 1)
    try:
        names = sorted(os.listdir(real), key=lambda s: s.lower())
    except PermissionError:
        out_json({"ok": False, "error": "permission denied"}, 1)
    entries = []
    for name in names[:500]:
        full = os.path.join(real, name)
        try:
            st = os.lstat(full)
        except OSError:
            continue
        is_link = stat.S_ISLNK(st.st_mode)
        is_dir = stat.S_ISDIR(st.st_mode)
        target_real = os.path.realpath(full) if is_link else full
        if is_link and os.path.isdir(target_real):
            is_dir = True
        owner = pwd.getpwuid(st.st_uid).pw_name if pwd else str(st.st_uid)
        group = grp.getgrgid(st.st_gid).gr_name if grp else str(st.st_gid)
        entries.append(
            {
                "name": name,
                "path": full,
                "type": "dir" if is_dir else ("link" if is_link else "file"),
                "size": 0 if is_dir else st.st_size,
                "mode": stat.filemode(st.st_mode),
                "octal": oct(stat.S_IMODE(st.st_mode))[2:],
                "owner": owner,
                "group": group,
                "mtime": int(st.st_mtime),
                "restricted": (not is_dir) and is_denied_file(target_real, cfg),
            }
        )
    entries.sort(key=lambda e: (0 if e["type"] == "dir" else 1, e["name"].lower()))
    parent = os.path.dirname(real) if real != "/" else None
    out_json({"ok": True, "path": real, "parent": parent, "truncated": len(names) > 500, "total": len(names), "entries": entries})


def cmd_file_read(cfg: dict, req_path: str) -> None:
    if not req_path or not req_path.startswith("/"):
        out_json({"ok": False, "error": "path must be absolute"}, 2)
    real = os.path.realpath(req_path)
    if is_denied_file(real, cfg):
        out_json({"ok": False, "error": "安全红线：禁止通过 Web 控制台读取私钥、密码或数据库原文件"}, 4)
    if not os.path.isfile(real):
        out_json({"ok": False, "error": "not a regular file"}, 1)
    st = os.stat(real)
    max_bytes = 512 * 1024
    truncated = st.st_size > max_bytes
    with open(real, "rb") as f:
        raw = f.read(max_bytes)
    if b"\x00" in raw[:4096]:
        out_json({"ok": True, "path": real, "binary": True, "size": st.st_size, "mtime": int(st.st_mtime), "content": "", "message": "二进制文件，不支持文本预览"})
    text = raw.decode("utf-8", errors="replace")
    redacted = False
    out_lines = []
    for line in text.splitlines():
        m = REDACT_LINE_RE.match(line)
        if m:
            out_lines.append(f"{m.group(1)}[REDACTED_BY_SECURITY_POLICY]")
            redacted = True
        else:
            out_lines.append(line)
    out_json({"ok": True, "path": real, "binary": False, "size": st.st_size, "mtime": int(st.st_mtime), "truncated": truncated, "redacted": redacted, "content": "\n".join(out_lines)})


def main() -> None:
    argv = sys.argv[1:]
    cfg_path = DEFAULT_CONFIG_PATH
    if len(argv) >= 2 and argv[0] == "--config":
        cfg_path = argv[1]
        argv = argv[2:]
    cfg = load_config(cfg_path)

    if not argv:
        out_json({"ok": False, "error": "missing command"}, 2)
    cmd = argv[0]
    if cmd == "xui-read":
        cmd_xui_read(cfg)
    elif cmd == "restart-service" and len(argv) == 2:
        cmd_restart_service(cfg, argv[1])
    elif cmd == "sync-sub":
        cmd_sync_sub(cfg)
    elif cmd == "warp-heal":
        cmd_warp_heal(cfg)
    elif cmd == "service-logs" and len(argv) == 3:
        cmd_service_logs(cfg, argv[1], argv[2])
    elif cmd == "clash-write" and len(argv) == 2:
        cmd_clash_write(cfg, argv[1])
    elif cmd == "clash-rollback" and len(argv) == 3:
        cmd_clash_rollback(cfg, argv[1], argv[2])
    elif cmd == "security-snapshot":
        cmd_security_snapshot(cfg)
    elif cmd == "file-list" and len(argv) == 2:
        cmd_file_list(cfg, argv[1])
    elif cmd == "file-read" and len(argv) == 2:
        cmd_file_read(cfg, argv[1])
    else:
        out_json({"ok": False, "error": "unsupported command"}, 2)


if __name__ == "__main__":
    main()
