"""Safe File Tree Explorer: fast direct reads for readable paths + scoped helper fallback."""
import json
import os
import re
import stat
import subprocess

try:
    import grp
    import pwd
except ImportError:
    grp = None
    pwd = None

DENY_EXACT = {"/etc/shadow", "/etc/shadow-", "/etc/gshadow", "/etc/gshadow-", "/etc/sudoers", "/etc/x-ui/x-ui.db", "/etc/liteops/config.json"}
DENY_PREFIXES = ("/proc/", "/sys/", "/dev/", "/root/.ssh/", "/etc/ssh/ssh_host_", "/etc/ssl/private/", "/etc/x-ui/", "/etc/liteops/")
DENY_BASENAME_RE = re.compile(r"(privkey\.pem|\.key$|id_rsa|id_ed25519|id_ecdsa|authorized_keys|shadow|gshadow|\.p12$|\.pfx$)", re.I)
REDACT_LINE_RE = re.compile(r"^(\s*(?:PrivateKey|PresharedKey|Password|password_hash|Secret|ApiKey|Token)\s*[:=]\s*)(.+)$", re.I)


def _is_denied_file(real_path: str) -> bool:
    if real_path in DENY_EXACT:
        return True
    for pref in DENY_PREFIXES:
        if real_path.startswith(pref):
            return True
    return bool(DENY_BASENAME_RE.search(os.path.basename(real_path)))


def get_bookmarks(cfg: dict) -> list[dict]:
    return (cfg.get("files") or {}).get("bookmarks") or [{"label": "Root /", "path": "/"}]


def _list_direct(req_path: str) -> dict:
    real = os.path.realpath(req_path)
    if not os.path.isdir(real):
        return {"ok": False, "error": "不是有效目录"}
    names = sorted(os.listdir(real), key=lambda s: s.lower())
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
                "restricted": (not is_dir) and _is_denied_file(target_real),
            }
        )
    entries.sort(key=lambda e: (0 if e["type"] == "dir" else 1, e["name"].lower()))
    parent = os.path.dirname(real) if real != "/" else None
    return {"ok": True, "path": real, "parent": parent, "truncated": len(names) > 500, "total": len(names), "entries": entries}


def _read_direct(req_path: str) -> dict:
    real = os.path.realpath(req_path)
    if _is_denied_file(real):
        return {"ok": False, "error": "安全红线：禁止通过 Web 控制台读取私钥、密码或数据库原文件"}
    if not os.path.isfile(real):
        return {"ok": False, "error": "不是普通文件"}
    st = os.stat(real)
    max_bytes = 512 * 1024
    truncated = st.st_size > max_bytes
    with open(real, "rb") as f:
        raw = f.read(max_bytes)
    if b"\x00" in raw[:4096]:
        return {"ok": True, "path": real, "binary": True, "size": st.st_size, "mtime": int(st.st_mtime), "content": "", "message": "二进制文件，不支持文本预览"}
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
    return {"ok": True, "path": real, "binary": False, "size": st.st_size, "mtime": int(st.st_mtime), "truncated": truncated, "redacted": redacted, "content": "\n".join(out_lines)}


def list_directory(cfg: dict, path: str) -> dict:
    if not path or not path.startswith("/"):
        return {"ok": False, "error": "路径必须为绝对路径"}
    try:
        return _list_direct(path)
    except PermissionError:
        pass
    except Exception as e:
        return {"ok": False, "error": str(e)}
    helper = cfg.get("helper_path", "/opt/liteops/liteops/helper.py")
    try:
        r = subprocess.run(["sudo", "-n", "/usr/bin/python3", "-B", helper, "file-list", path], capture_output=True, text=True, timeout=12)
        return json.loads(r.stdout) if r.stdout.strip() else {"ok": False, "error": r.stderr.strip() or "列表读取失败"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def read_file_preview(cfg: dict, path: str) -> dict:
    if not path or not path.startswith("/"):
        return {"ok": False, "error": "路径必须为绝对路径"}
    if _is_denied_file(os.path.realpath(path)):
        return {"ok": False, "error": "安全红线：禁止通过 Web 控制台读取私钥、密码或数据库原文件"}
    try:
        return _read_direct(path)
    except PermissionError:
        pass
    except Exception as e:
        return {"ok": False, "error": str(e)}
    helper = cfg.get("helper_path", "/opt/liteops/liteops/helper.py")
    try:
        r = subprocess.run(["sudo", "-n", "/usr/bin/python3", "-B", helper, "file-read", path], capture_output=True, text=True, timeout=12)
        return json.loads(r.stdout) if r.stdout.strip() else {"ok": False, "error": r.stderr.strip() or "文件读取失败"}
    except Exception as e:
        return {"ok": False, "error": str(e)}
