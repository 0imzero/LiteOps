"""Config-driven Clash YAML reader, validator, atomic saver, and backup rollback manager."""
import hashlib
import json
import os
import subprocess

from liteops.db import OpsDB


def _profiles_dict(cfg: dict) -> dict[str, dict]:
    out = {}
    for p in (cfg.get("clash_editor") or {}).get("profiles", []):
        if isinstance(p, dict) and p.get("id") and p.get("path"):
            out[str(p["id"])] = {"label": str(p.get("label") or p["id"]), "path": str(p["path"])}
    return out


def _backup_dir(cfg: dict) -> str:
    return (cfg.get("clash_editor") or {}).get("backup_dir", "/var/lib/liteops/backups/clash")


def _list_backups(cfg: dict, profile: str) -> list[dict]:
    bdir = _backup_dir(cfg)
    out = []
    if not os.path.isdir(bdir):
        return out
    prefix = f"{profile}_"
    for name in sorted(os.listdir(bdir), reverse=True):
        if name.startswith(prefix) and name.endswith(".yaml"):
            full = os.path.join(bdir, name)
            try:
                st = os.stat(full)
                out.append({"name": name, "size": st.st_size, "mtime": int(st.st_mtime)})
            except OSError:
                pass
    return out[:10]


def list_profiles(cfg: dict) -> dict:
    profiles = _profiles_dict(cfg)
    items = []
    for key, meta in profiles.items():
        path = meta["path"]
        exists = os.path.isfile(path)
        size = 0
        mtime = 0
        sha = ""
        if exists:
            try:
                st = os.stat(path)
                size = st.st_size
                mtime = int(st.st_mtime)
                with open(path, "rb") as f:
                    sha = hashlib.sha256(f.read()).hexdigest()
            except OSError:
                pass
        items.append(
            {
                "profile": key,
                "label": meta["label"],
                "path": path,
                "exists": exists,
                "size": size,
                "mtime": mtime,
                "sha256": sha,
                "backup_count": len(_list_backups(cfg, key)),
            }
        )
    return {"ok": True, "profiles": items}


def read_profile(cfg: dict, profile: str) -> tuple[int, dict]:
    profiles = _profiles_dict(cfg)
    if profile not in profiles:
        return 404, {"error": "未知的订阅配置"}
    meta = profiles[profile]
    path = meta["path"]
    if not os.path.isfile(path):
        return 404, {"error": f"文件不存在: {path}"}
    try:
        with open(path, "rb") as f:
            raw = f.read()
        st = os.stat(path)
        return 200, {
            "ok": True,
            "profile": profile,
            "label": meta["label"],
            "path": path,
            "size": st.st_size,
            "mtime": int(st.st_mtime),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "content": raw.decode("utf-8", errors="replace"),
            "backups": _list_backups(cfg, profile),
        }
    except OSError as e:
        return 500, {"error": str(e)}


def save_profile(cfg: dict, profile: str, content: str, expected_sha256: str, client_ip: str, db: OpsDB) -> tuple[int, dict]:
    profiles = _profiles_dict(cfg)
    if profile not in profiles:
        return 404, {"error": "未知的订阅配置"}
    helper = cfg.get("helper_path", "/opt/liteops/liteops/helper.py")
    payload = json.dumps({"content": content, "expected_sha256": expected_sha256})
    try:
        r = subprocess.run(
            ["sudo", "-n", "/usr/bin/python3", "-B", helper, "clash-write", profile],
            input=payload,
            capture_output=True,
            text=True,
            timeout=15,
        )
        data = json.loads(r.stdout) if r.stdout.strip() else {"ok": False, "error": r.stderr.strip() or "保存失败"}
        ok = r.returncode == 0 and bool(data.get("ok"))
        db.add_audit(
            client_ip,
            "clash_edit",
            profile,
            ok,
            f"backup={data.get('backup', '')}" if ok else str(data.get("validation_errors") or data.get("error", "")),
        )
        if ok:
            data["backups"] = _list_backups(cfg, profile)
            return 200, data
        if r.returncode == 3:
            return 409, data
        if r.returncode == 4:
            return 422, data
        return 500, data
    except Exception as e:
        db.add_audit(client_ip, "clash_edit", profile, False, str(e))
        return 500, {"error": str(e)}


def rollback_profile(cfg: dict, profile: str, backup_name: str, client_ip: str, db: OpsDB) -> tuple[int, dict]:
    profiles = _profiles_dict(cfg)
    if profile not in profiles:
        return 404, {"error": "未知的订阅配置"}
    helper = cfg.get("helper_path", "/opt/liteops/liteops/helper.py")
    try:
        r = subprocess.run(
            ["sudo", "-n", "/usr/bin/python3", "-B", helper, "clash-rollback", profile, backup_name],
            capture_output=True,
            text=True,
            timeout=15,
        )
        data = json.loads(r.stdout) if r.stdout.strip() else {"ok": False, "error": r.stderr.strip() or "回滚失败"}
        ok = r.returncode == 0 and bool(data.get("ok"))
        db.add_audit(
            client_ip,
            "clash_rollback",
            f"{profile}<-{backup_name}",
            ok,
            "restored" if ok else str(data.get("error", "")),
        )
        if ok:
            data["backups"] = _list_backups(cfg, profile)
            return 200, data
        return 400, data
    except Exception as e:
        db.add_audit(client_ip, "clash_rollback", profile, False, str(e))
        return 500, {"error": str(e)}
