#!/usr/bin/env python3
"""
LiteOps — Lightweight Linux VPS & Optional Proxy Ops Console Server.
Pure Python 3 stdlib, zero third-party runtime dependencies.
"""
import argparse
import gzip
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import mimetypes
import os
import signal
import sys
import tempfile
import threading
import time
from http import cookies as http_cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from liteops import __version__
from liteops.actions.clash_cfg import list_profiles, read_profile, rollback_profile, save_profile
from liteops.actions.jobs import JobManager
from liteops.actions.ops import OpsController
from liteops.actions.ssh_ws import SshManager
from liteops.auth import AuthManager, hash_password
from liteops.collectors.files import get_bookmarks, list_directory, read_file_preview
from liteops.collectors.geoip import resolve_ips_cached
from liteops.collectors.security import get_security_overview
from liteops.collectors.services import get_service_logs, get_services_status
from liteops.collectors.system import get_live_metrics, get_server_info
from liteops.collectors.warp import get_warp_status, get_watchdog_logs
from liteops.collectors.xui import get_users_traffic
from liteops.config import DEFAULT_CONFIG, load_config
from liteops.db import OpsDB
from liteops.demo_data import DemoProvider
from liteops.sampler import sample_user_ip_traffic

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")


class AppContext:
    def __init__(self, cfg: dict, demo_mode: bool = False):
        self.cfg = cfg
        self.demo_mode = demo_mode
        self.demo = DemoProvider() if demo_mode else None
        self.version = __version__
        self.site_title = str(cfg.get("site_title") or "LiteOps")

        raw_bp = str(cfg.get("base_path", "admin")).strip("/")
        self.base_path = "/" if not raw_bp else f"/{raw_bp}/"

        self.modules = dict(DEFAULT_CONFIG["modules"])
        self.modules.update(cfg.get("modules") or {})
        if demo_mode:
            for k in self.modules:
                self.modules[k] = True

        perms = dict(DEFAULT_CONFIG["permissions"])
        perms.update(cfg.get("permissions") or {})
        self.allow_service_restart = bool(perms.get("allow_service_restart", True))
        self.allow_clash_edit = bool(perms.get("allow_clash_edit", True))
        self.allow_file_browser = bool(perms.get("allow_file_browser", True))
        self.allow_web_ssh = bool(perms.get("allow_web_ssh", True))

        self.xui_panel_url = str((cfg.get("xui") or {}).get("panel_url", ""))
        self.has_sync_script = bool((cfg.get("xui") or {}).get("sync_script")) or demo_mode
        self.has_warp_watchdog = bool((cfg.get("warp") or {}).get("watchdog_script")) or demo_mode
        self.thresholds = cfg.get("thresholds", {})
        self.allowed_origins = set(cfg.get("allowed_origins", []))
        self.secure_cookie = False if demo_mode else bool(cfg.get("secure_cookie", True))

        db_path = cfg.get("db_path", "/var/lib/liteops/ops.db")
        if demo_mode:
            db_path = os.path.join(tempfile.gettempdir(), "liteops_demo.db")
        self.db = OpsDB(db_path)

        pwd_hash = cfg.get("password_hash", "")
        if demo_mode and not pwd_hash:
            pwd_hash = hash_password("demo")
        self.auth = AuthManager(
            password_hash=pwd_hash,
            cookie_name="liteops_sid",
            cookie_path="/" if demo_mode else self.base_path,
        )

        lock_dir = "" if demo_mode else cfg.get("lock_dir", "/run/liteops")
        self.jobs = JobManager(lock_dir)
        self.ops = OpsController(self.jobs, self.db, cfg)
        self.ssh = SshManager(self.db, demo_mode=demo_mode)
        self._static_cache: dict[str, tuple[bytes, bytes, str, str]] = {}

        if demo_mode and not self.db.get_audit(1):
            self.db.add_audit("198.51.100.10", "login", "admin", True, "Demo session initialized")
            self.db.add_audit("198.51.100.10", "warp_heal", "wireproxy", True, "ep=162.159.192.5:2408 gemini=JPN")
            self.db.add_audit("198.51.100.10", "service_restart", "nginx", True, "status=succeeded")

    def load_static(self, rel_path: str):
        safe_rel = os.path.normpath(rel_path).lstrip(os.sep)
        if safe_rel.startswith("..") or os.path.isabs(safe_rel):
            return None
        full = os.path.join(STATIC_DIR, safe_rel)
        if not os.path.isfile(full):
            return None
        cached = self._static_cache.get(safe_rel)
        if cached and not self.demo_mode:
            return cached
        with open(full, "rb") as f:
            raw = f.read()
        gz = gzip.compress(raw, compresslevel=6)
        etag = '"' + hashlib.sha256(raw).hexdigest()[:16] + '"'
        ctype, _ = mimetypes.guess_type(full)
        if full.endswith(".js"):
            ctype = "application/javascript; charset=utf-8"
        elif full.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        elif full.endswith(".html"):
            ctype = "text/html; charset=utf-8"
        elif full.endswith(".json"):
            ctype = "application/json; charset=utf-8"
        elif full.endswith(".svg"):
            ctype = "image/svg+xml"
        else:
            ctype = ctype or "application/octet-stream"
        val = (raw, gz, etag, ctype)
        self._static_cache[safe_rel] = val
        return val


def make_handler(app: AppContext, logger: logging.Logger):
    class OpsHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = f"LiteOps/{app.version}"
        sys_version = ""

        def log_message(self, fmt: str, *args) -> None:
            logger.info("%s %s", self._client_ip(), fmt % args)

        def _client_ip(self) -> str:
            hdr = self.headers.get("X-Real-IP") or self.headers.get("X-Forwarded-For")
            if hdr:
                return hdr.split(",")[0].strip()
            return self.client_address[0]

        def _get_sid(self):
            raw = self.headers.get("Cookie", "")
            if not raw:
                return None
            c = http_cookies.SimpleCookie()
            try:
                c.load(raw)
                m = c.get(app.auth.cookie_name)
                return m.value if m else None
            except Exception:
                return None

        def _cookie_options(self) -> tuple[bool, str]:
            """Adapt cookie Path and Secure flag for direct loopback (e.g. SSH tunnel) vs HTTPS reverse proxy."""
            if app.demo_mode:
                return False, "/"
            via_proxy = bool(
                self.headers.get("X-Forwarded-Proto")
                or self.headers.get("X-Real-IP")
                or self.headers.get("X-Forwarded-For")
            )
            host_hdr = (self.headers.get("Host") or "").strip().lower()
            host_only = host_hdr.rsplit(":", 1)[0] if (":" in host_hdr and not host_hdr.endswith("]")) else host_hdr
            is_local_host = host_only in ("127.0.0.1", "localhost", "[::1]", "")
            is_local_peer = self.client_address[0] in ("127.0.0.1", "::1")
            if not via_proxy and is_local_peer and is_local_host:
                return False, "/"
            return app.secure_cookie, app.base_path

        def _check_origin(self) -> bool:
            origin = self.headers.get("Origin")
            if not origin:
                return True
            if app.allowed_origins and origin in app.allowed_origins:
                return True
            host = self.headers.get("Host", "")
            proto = self.headers.get("X-Forwarded-Proto", "https")
            return origin == f"{proto}://{host}" or origin == f"http://{host}"

        def _read_json_body(self, max_len: int = 1024 * 1024):
            try:
                cl = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None, "invalid Content-Length"
            if cl > max_len:
                return None, "payload too large"
            raw = self.rfile.read(cl) if cl > 0 else b"{}"
            try:
                return json.loads(raw.decode("utf-8")), ""
            except Exception as e:
                return None, f"invalid JSON: {e}"

        def _send_json(self, status: int, data: dict, extra_headers: list[tuple[str, str]] = None) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            ae = self.headers.get("Accept-Encoding", "")
            use_gz = "gzip" in ae and len(body) > 512
            payload = gzip.compress(body, compresslevel=5) if use_gz else body

            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            if status >= 400:
                self.close_connection = True
                self.send_header("Connection", "close")
            if use_gz:
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            if extra_headers:
                for k, v in extra_headers:
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(payload)

        def _send_static(self, rel_path: str) -> None:
            item = app.load_static(rel_path)
            if not item:
                self._send_json(404, {"error": "not found"})
                return
            raw, gz, etag, ctype = item
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.end_headers()
                return
            use_gz = "gzip" in self.headers.get("Accept-Encoding", "") and len(raw) > 256
            payload = gz if use_gz else raw
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache" if rel_path.endswith(".html") else "public, max-age=3600")
            self.send_header("Content-Length", str(len(payload)))
            if use_gz:
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
            self.end_headers()
            self.wfile.write(payload)

        def _require_auth(self):
            sess = app.auth.get_session(self._get_sid())
            if not sess:
                self._send_json(401, {"error": "unauthorized", "message": "请先登录"})
                return None
            return sess

        def _require_write(self):
            sess = self._require_auth()
            if not sess:
                return None
            if not self._check_origin():
                self._send_json(403, {"error": "origin_forbidden", "message": "非法请求来源"})
                return None
            token = self.headers.get("X-CSRF-Token")
            if not app.auth.verify_csrf(sess, token):
                self._send_json(403, {"error": "csrf_invalid", "message": "CSRF 校验失败，请刷新页面"})
                return None
            return sess

        def _require_module(self, name: str) -> bool:
            if not app.modules.get(name):
                self._send_json(404, {"error": f"module '{name}' is disabled"})
                return False
            return True

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path in ("/", "/index.html"):
                self._send_static("index.html")
                return
            if path in ("/app.css", "/app.js", "/qr.js", "/term.js", "/charts.js", "/manifest.json", "/icon.svg"):
                self._send_static(path.lstrip("/"))
                return
            if path == "/api/v1/health":
                self._send_json(200, {"ok": True, "version": app.version, "demo": app.demo_mode})
                return

            if path == "/api/v1/ssh/ws":
                if not app.modules.get("web_ssh") or not app.allow_web_ssh:
                    self._send_json(403, {"error": "web ssh disabled"})
                    return
                upgrade = self.headers.get("Upgrade", "").lower()
                ws_key = self.headers.get("Sec-WebSocket-Key", "")
                ticket = qs.get("ticket", [""])[0]
                if upgrade != "websocket" or not ws_key or not ticket:
                    self._send_json(400, {"error": "invalid websocket upgrade request"})
                    return
                info = app.ssh.consume_ticket(ticket, self._client_ip())
                if not info:
                    self._send_json(403, {"error": "invalid or expired ssh ticket"})
                    return
                try:
                    cols = int(qs.get("cols", ["100"])[0])
                    rows = int(qs.get("rows", ["30"])[0])
                except ValueError:
                    cols, rows = 100, 30
                self.close_connection = True
                app.ssh.handle_ws_session(self.connection, ws_key, info, cols=cols, rows=rows)
                return

            if path == "/api/v1/auth/me":
                sess = app.auth.get_session(self._get_sid())
                base_meta = {
                    "version": app.version,
                    "site_title": app.site_title,
                    "demo": app.demo_mode,
                }
                if not sess:
                    self._send_json(200, {"authenticated": False, **base_meta})
                    return
                self._send_json(
                    200,
                    {
                        "authenticated": True,
                        "csrf_token": sess["csrf"],
                        **base_meta,
                        "modules": app.modules,
                        "features": {
                            "allow_service_restart": app.allow_service_restart,
                            "allow_clash_edit": app.allow_clash_edit,
                            "allow_file_browser": app.allow_file_browser,
                            "allow_web_ssh": app.allow_web_ssh,
                            "xui_panel_url": app.xui_panel_url,
                            "has_sync_script": app.has_sync_script,
                            "has_warp_watchdog": app.has_warp_watchdog,
                        },
                    },
                )
                return

            sess = self._require_auth()
            if not sess:
                return

            try:
                if path == "/api/v1/metrics/live":
                    self._send_json(200, app.demo.live_metrics() if app.demo else get_live_metrics(app.thresholds))
                elif path == "/api/v1/metrics/history":
                    rk = qs.get("range", ["24h"])[0]
                    self._send_json(200, app.demo.history(rk) if app.demo else app.db.get_history(rk))
                elif path == "/api/v1/system/info":
                    self._send_json(200, app.demo.server_info() if app.demo else get_server_info())
                elif path == "/api/v1/services":
                    self._send_json(200, app.demo.services() if app.demo else get_services_status(app.cfg))
                elif path.startswith("/api/v1/services/") and path.endswith("/logs"):
                    svc = path[len("/api/v1/services/") : -len("/logs")]
                    lines = int(qs.get("lines", ["80"])[0])
                    if app.demo:
                        self._send_json(
                            200,
                            {
                                "ok": True,
                                "service": svc,
                                "lines": [
                                    f"2026-11-28T04:10:01+0900 demo-vps-01 {svc}[1024]: service health check passed",
                                    f"2026-11-28T04:15:02+0900 demo-vps-01 {svc}[1024]: steady state (RSS within budget)",
                                    f"2026-11-28T04:20:05+0900 demo-vps-01 {svc}[1024]: demo journald tail output",
                                ],
                            },
                        )
                    else:
                        self._send_json(200, get_service_logs(app.cfg, svc, lines))
                elif path == "/api/v1/users":
                    if not self._require_module("xui"):
                        return
                    force = qs.get("force", ["0"])[0] == "1"
                    self._send_json(200, app.demo.users() if app.demo else get_users_traffic(app.cfg, force=force, db=app.db))
                elif path == "/api/v1/users/analytics":
                    if not self._require_module("xui"):
                        return
                    rk = qs.get("range", ["24h"])[0]
                    em = qs.get("email", ["all"])[0]
                    if app.demo:
                        self._send_json(200, app.demo.analytics(rk, em))
                        return
                    xui_cfg = app.cfg.get("xui") or {}
                    known = list((xui_cfg.get("user_aliases") or {}).keys())
                    exempt = list(xui_cfg.get("abuse_exempt_emails") or [])
                    data = app.db.get_user_ip_analytics(rk, em, known_emails=known, exempt_emails=exempt)
                    missing = [r["ip"] for r in data.get("ip_records", []) if r["ip"] != "unknown" and not r.get("country")]
                    if missing:
                        resolve_ips_cached(app.db, missing, max_remote=6)
                        data = app.db.get_user_ip_analytics(rk, em, known_emails=known, exempt_emails=exempt)
                    self._send_json(200, data)
                elif path == "/api/v1/warp/status":
                    if not self._require_module("warp"):
                        return
                    force = qs.get("force", ["0"])[0] == "1"
                    self._send_json(200, app.demo.warp_status() if app.demo else get_warp_status(app.cfg, force=force))
                elif path == "/api/v1/warp/logs":
                    if not self._require_module("warp"):
                        return
                    lines = int(qs.get("lines", ["100"])[0])
                    self._send_json(200, app.demo.warp_logs() if app.demo else get_watchdog_logs(app.cfg, lines))
                elif path.startswith("/api/v1/jobs/"):
                    jid = path[len("/api/v1/jobs/") :]
                    job = app.jobs.get_job(jid)
                    if not job:
                        self._send_json(404, {"error": "job not found"})
                    else:
                        self._send_json(200, job)
                elif path == "/api/v1/configs/clash":
                    if not self._require_module("clash_editor"):
                        return
                    self._send_json(200, app.demo.clash_profiles() if app.demo else list_profiles(app.cfg))
                elif path.startswith("/api/v1/configs/clash/"):
                    if not self._require_module("clash_editor"):
                        return
                    prof = path[len("/api/v1/configs/clash/") :]
                    code, data = app.demo.read_clash(prof) if app.demo else read_profile(app.cfg, prof)
                    self._send_json(code, data)
                elif path == "/api/v1/security/overview":
                    force = qs.get("force", ["0"])[0] == "1"
                    self._send_json(200, app.demo.security() if app.demo else get_security_overview(app.cfg, force=force))
                elif path == "/api/v1/audit":
                    lim = int(qs.get("limit", ["50"])[0])
                    self._send_json(200, {"ok": True, "logs": app.db.get_audit(lim)})
                elif path == "/api/v1/files/bookmarks":
                    if not self._require_module("files"):
                        return
                    self._send_json(200, {"ok": True, "bookmarks": get_bookmarks(app.cfg)})
                elif path == "/api/v1/files/tree":
                    if not self._require_module("files"):
                        return
                    if not app.allow_file_browser:
                        self._send_json(403, {"error": "文件浏览功能已禁用"})
                        return
                    default_dir = "/etc" if app.demo else (get_bookmarks(app.cfg)[0]["path"])
                    target = qs.get("path", [default_dir])[0]
                    self._send_json(200, app.demo.list_dir(target) if app.demo else list_directory(app.cfg, target))
                elif path == "/api/v1/files/content":
                    if not self._require_module("files"):
                        return
                    if not app.allow_file_browser:
                        self._send_json(403, {"error": "文件浏览功能已禁用"})
                        return
                    target = qs.get("path", [""])[0]
                    self._send_json(200, app.demo.read_file(target) if app.demo else read_file_preview(app.cfg, target))
                else:
                    self._send_json(404, {"error": "endpoint not found"})
            except Exception as e:
                logger.exception("GET %s error", path)
                self._send_json(500, {"error": str(e)})

        def _drain_body(self, max_len: int = 16384) -> None:
            try:
                cl = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                cl = 0
            if 0 < cl <= max_len:
                try:
                    self.rfile.read(cl)
                except OSError:
                    self.close_connection = True
            elif cl > max_len:
                self.close_connection = True

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            ip = self._client_ip()

            if path == "/api/v1/auth/login":
                body, err = self._read_json_body(4096)
                if err:
                    self._send_json(400, {"error": err})
                    return
                pwd = str(body.get("password", ""))
                ok, sess, msg = app.auth.login(pwd, ip)
                app.db.add_audit(ip, "login", "admin", ok, msg)
                if not ok or not sess:
                    status = 429 if "锁定" in msg else 401
                    self._send_json(status, {"ok": False, "error": msg})
                    return
                sec, cpath = self._cookie_options()
                cookie = app.auth.make_set_cookie(sess["sid"], secure=sec, path=cpath)
                self._send_json(
                    200,
                    {"ok": True, "csrf_token": sess["csrf"]},
                    extra_headers=[("Set-Cookie", cookie)],
                )
                return

            sess = self._require_write()
            if not sess:
                return

            try:
                if path == "/api/v1/auth/logout":
                    self._drain_body()
                    app.auth.logout(sess["sid"])
                    app.db.add_audit(ip, "logout", "admin", True, "")
                    sec, cpath = self._cookie_options()
                    cookie = app.auth.make_clear_cookie(secure=sec, path=cpath)
                    self._send_json(200, {"ok": True}, extra_headers=[("Set-Cookie", cookie)])
                elif path.startswith("/api/v1/services/") and path.endswith("/restart"):
                    self._drain_body()
                    if not app.allow_service_restart:
                        self._send_json(403, {"error": "服务重启权限已关闭"})
                        return
                    svc = path[len("/api/v1/services/") : -len("/restart")]
                    if app.demo:
                        def demo_runner(append_output):
                            append_output(f"[Demo] Simulating controlled restart for {svc}...\n")
                            time.sleep(0.4)
                            append_output(f"[Demo] systemctl is-active {svc} -> active\n")
                            return {"ok": True, "exit_code": 0}
                        _, job = app.jobs.start_job(
                            f"restart_{svc}",
                            f"restart_{svc}",
                            demo_runner,
                            lambda j: app.db.add_audit(ip, "service_restart", svc, True, "demo"),
                        )
                        self._send_json(202, {"job_id": job["job_id"], "action": job["action"], "status": "running", "message": f"[Demo] 已提交重启 {svc}"})
                        return
                    code, data = app.ops.restart_service(svc, ip)
                    self._send_json(code, data)
                elif path == "/api/v1/subscriptions/sync":
                    self._drain_body()
                    if not self._require_module("xui"):
                        return
                    if app.demo:
                        def demo_sync(append_output):
                            append_output("[Demo] Syncing subscription headers...\n[alice] HTTP/2 200\n[bob] HTTP/2 200\n")
                            time.sleep(0.3)
                            return {"ok": True, "exit_code": 0}
                        _, job = app.jobs.start_job("sync_sub", "sync_sub", demo_sync, lambda j: app.db.add_audit(ip, "sync_subscriptions", "demo", True, "demo"))
                        self._send_json(202, {"job_id": job["job_id"], "action": "sync_sub", "status": "running", "message": "[Demo] 同步已提交"})
                        return
                    code, data = app.ops.sync_subscriptions(ip)
                    self._send_json(code, data)
                elif path == "/api/v1/users/sample-now":
                    self._drain_body()
                    if not self._require_module("xui"):
                        return
                    if app.demo:
                        self._send_json(200, {"ok": True, "inserted": 3, "ips_checked": 4, "demo": True})
                        return
                    res = sample_user_ip_traffic(app.db, app.cfg)
                    self._send_json(200 if res.get("ok") else 500, res)
                elif path == "/api/v1/users/abuse-ack":
                    if not self._require_module("xui"):
                        return
                    body, err = self._read_json_body(4096)
                    if err:
                        self._send_json(400, {"error": err})
                        return
                    email = str(body.get("email", "")).strip()[:128]
                    action = str(body.get("action", "")).strip()
                    if not email or action not in ("ack_24h", "exempt", "restore"):
                        self._send_json(400, {"error": "参数无效：需提供 email 与合法的 action (ack_24h / exempt / restore)"})
                        return
                    if app.demo:
                        res = app.demo.set_abuse_ack(email, action)
                        app.db.add_audit(ip, "abuse_ack", email, True, f"{action} (demo)")
                        self._send_json(200, res)
                        return
                    until_ts = 0
                    if action == "ack_24h":
                        until_ts = int(time.time()) + 86400
                        app.db.set_abuse_ack(email, "ack_24h", until_ts)
                    elif action == "exempt":
                        app.db.set_abuse_ack(email, "exempt", 0)
                    else:
                        app.db.clear_abuse_ack(email)
                    app.db.add_audit(ip, "abuse_ack", email, True, action)
                    self._send_json(200, {"ok": True, "email": email, "action": action, "until_ts": until_ts})
                elif path == "/api/v1/ssh/ticket":
                    if not self._require_module("web_ssh"):
                        return
                    if not app.allow_web_ssh:
                        self._send_json(403, {"error": "Web SSH 权限已关闭"})
                        return
                    body, err = self._read_json_body(4096)
                    if err:
                        self._send_json(400, {"error": err})
                        return
                    code, data = app.ssh.create_ticket(
                        body.get("host", "127.0.0.1"),
                        body.get("port", 22),
                        body.get("username", "root"),
                        ip,
                    )
                    self._send_json(code, data)
                elif path == "/api/v1/warp/heal":
                    self._drain_body()
                    if not self._require_module("warp"):
                        return
                    if app.demo:
                        def demo_heal(append_output):
                            append_output("[Demo] Probing WARP egress via 127.0.0.1:40000...\n")
                            time.sleep(0.4)
                            append_output("[Demo] OK: ep=162.159.192.5:2408 ip=2001:db8:bac5:4303::1cc gemini_cc=JPN\n")
                            return {"ok": True, "exit_code": 0}
                        _, job = app.jobs.start_job("warp_heal", "warp_heal", demo_heal, lambda j: app.db.add_audit(ip, "warp_heal", "wireproxy", True, "demo"))
                        self._send_json(202, {"job_id": job["job_id"], "action": "warp_heal", "status": "running", "message": "[Demo] 已启动自愈检查"})
                        return
                    code, data = app.ops.trigger_warp_heal(ip)
                    self._send_json(code, data)
                elif path.startswith("/api/v1/configs/clash/") and path.endswith("/rollback"):
                    if not self._require_module("clash_editor"):
                        return
                    if not app.allow_clash_edit:
                        self._send_json(403, {"error": "配置编辑/回滚权限已关闭"})
                        return
                    prof = path[len("/api/v1/configs/clash/") : -len("/rollback")]
                    body, err = self._read_json_body(4096)
                    if err:
                        self._send_json(400, {"error": err})
                        return
                    bname = str(body.get("backup", ""))
                    if app.demo:
                        self._send_json(200, {"ok": True, "profile": prof, "restored_from": bname, "demo": True})
                        return
                    code, data = rollback_profile(app.cfg, prof, bname, ip, app.db)
                    self._send_json(code, data)
                else:
                    self._send_json(404, {"error": "endpoint not found"})
            except Exception as e:
                logger.exception("POST %s error", path)
                self._send_json(500, {"error": str(e)})

        def do_PUT(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            ip = self._client_ip()
            sess = self._require_write()
            if not sess:
                return
            try:
                if path.startswith("/api/v1/configs/clash/"):
                    if not self._require_module("clash_editor"):
                        return
                    if not app.allow_clash_edit:
                        self._send_json(403, {"error": "配置编辑权限已关闭"})
                        return
                    prof = path[len("/api/v1/configs/clash/") :]
                    body, err = self._read_json_body(700 * 1024)
                    if err:
                        self._send_json(400, {"error": err})
                        return
                    content = body.get("content")
                    if not isinstance(content, str):
                        self._send_json(400, {"error": "content must be string"})
                        return
                    expected_sha = str(body.get("expected_sha256", ""))
                    if app.demo:
                        if prof not in app.demo.clash_files:
                            self._send_json(404, {"error": "unknown profile"})
                            return
                        app.demo.clash_files[prof] = content
                        app.db.add_audit(ip, "clash_edit", prof, True, "demo_saved")
                        self._send_json(200, {"ok": True, "profile": prof, "sha256": hashlib.sha256(content.encode()).hexdigest(), "backup": f"{prof}_demo.yaml"})
                        return
                    code, data = save_profile(app.cfg, prof, content, expected_sha, ip, app.db)
                    self._send_json(code, data)
                else:
                    self._send_json(404, {"error": "endpoint not found"})
            except Exception as e:
                logger.exception("PUT %s error", path)
                self._send_json(500, {"error": str(e)})

    return OpsHandler


def setup_logging(log_path: str, demo_mode: bool = False) -> logging.Logger:
    logger = logging.getLogger("liteops")
    logger.setLevel(logging.INFO)
    if logger.handlers:
        return logger
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    if not demo_mode and log_path:
        try:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            fh = RotatingFileHandler(log_path, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8")
            fh.setFormatter(fmt)
            logger.addHandler(fh)
        except OSError:
            pass
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    return logger


def create_server(cfg: dict, demo_mode: bool = False, host: str = "", port: int = 0) -> tuple[ThreadingHTTPServer, AppContext]:
    logger = setup_logging(cfg.get("log_path", ""), demo_mode=demo_mode)
    app = AppContext(cfg, demo_mode=demo_mode)
    bind_host = host or cfg.get("listen_host", "127.0.0.1")
    bind_port = port or int(cfg.get("listen_port", 18443))
    httpd = ThreadingHTTPServer((bind_host, bind_port), make_handler(app, logger))
    httpd.daemon_threads = True
    return httpd, app


def main() -> None:
    ap = argparse.ArgumentParser(description=f"LiteOps v{__version__} — Lightweight VPS Ops Console")
    ap.add_argument("--config", default="/etc/liteops/config.json", help="Path to config.json")
    ap.add_argument("--demo", action="store_true", help="Run locally with built-in demo data (password: demo)")
    ap.add_argument("--host", default="", help="Override listen host")
    ap.add_argument("--port", type=int, default=0, help="Override listen port")
    args = ap.parse_args()

    if args.demo:
        cfg = load_config("")
        cfg["site_title"] = "LiteOps Demo"
        cfg["base_path"] = ""
    else:
        if not os.path.exists(args.config):
            sys.stderr.write(f"Error: config file not found: {args.config}\n")
            sys.stderr.write("Tip: run `python3 -m liteops.server --demo` for local preview.\n")
            sys.exit(1)
        cfg = load_config(args.config)

    httpd, app = create_server(cfg, demo_mode=args.demo, host=args.host, port=args.port)
    bind_host, bind_port = httpd.server_address
    logger = logging.getLogger("liteops")

    def handle_sig(signum, _frame):
        logger.info("Received signal %s, shutting down...", signum)
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, handle_sig)
    signal.signal(signal.SIGINT, handle_sig)

    if args.demo:
        logger.info("LiteOps v%s DEMO listening on http://%s:%d/ (password: demo)", __version__, bind_host, bind_port)
    else:
        logger.info("LiteOps v%s listening on http://%s:%d (base_path=%s)", __version__, bind_host, bind_port, app.base_path)

    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        httpd.server_close()
        logger.info("LiteOps stopped.")


if __name__ == "__main__":
    main()
