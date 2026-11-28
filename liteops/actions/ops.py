"""Controlled operational actions: service restart, subscription sync, WARP self-healing."""
import json
import subprocess
import threading
import time

from liteops.actions.jobs import JobManager
from liteops.collectors.warp import get_warp_status, invalidate_warp_cache
from liteops.db import OpsDB

RESTART_COOLDOWN_SEC = 30.0


class OpsController:
    def __init__(self, jobs: JobManager, db: OpsDB, cfg: dict):
        self.jobs = jobs
        self.db = db
        self.cfg = cfg
        self.helper_cmd = ["sudo", "-n", "/usr/bin/python3", "-B", cfg.get("helper_path", "/opt/liteops/liteops/helper.py")]
        self._cd_lock = threading.Lock()
        self._last_restart: dict[str, float] = {}

    def _allowed_units(self) -> set[str]:
        names = {s["name"] for s in self.cfg.get("services", []) if isinstance(s, dict) and s.get("name")}
        wsvc = (self.cfg.get("warp") or {}).get("service_name")
        if wsvc:
            names.add(wsvc)
        if "x-ui" in names:
            names.add("xray")
        names.discard("ssh")
        names.discard("sshd")
        return names

    def restart_service(self, service: str, client_ip: str) -> tuple[int, dict]:
        if service not in self._allowed_units():
            return 400, {"error": f"服务 '{service}' 不在允许重启的白名单内"}
        unit = "x-ui" if service == "xray" else service
        warp_svc = (self.cfg.get("warp") or {}).get("service_name", "wireproxy")

        now = time.time()
        with self._cd_lock:
            last = self._last_restart.get(unit, 0.0)
            if now - last < RESTART_COOLDOWN_SEC:
                rem = int(RESTART_COOLDOWN_SEC - (now - last)) + 1
                return 429, {"error": f"操作冷却中，请 {rem} 秒后再重启 {unit}"}
            self._last_restart[unit] = now

        def runner(append_output):
            append_output(f"正在受控重启 {unit}...\n")
            r = subprocess.run(self.helper_cmd + ["restart-service", unit], capture_output=True, text=True, timeout=30)
            data = {}
            try:
                data = json.loads(r.stdout) if r.stdout.strip() else {}
            except Exception:
                data = {"ok": False, "error": r.stdout.strip() or r.stderr.strip()}
            if data.get("output"):
                append_output(data["output"] + "\n")
            if data.get("error"):
                append_output("ERROR: " + data["error"] + "\n")
            if unit == warp_svc:
                invalidate_warp_cache()
            return {
                "ok": bool(data.get("ok")) and r.returncode == 0,
                "exit_code": r.returncode,
                "result": data,
                "error": data.get("error", ""),
            }

        def on_done(job: dict):
            self.db.add_audit(
                client_ip,
                "service_restart",
                unit,
                job["status"] == "succeeded",
                job.get("error") or f"status={job['status']}",
            )

        started, job = self.jobs.start_job(f"restart_{unit}", f"restart_{unit}", runner, on_done)
        if not started:
            return 409, {
                "error": "job_already_running",
                "active_job_id": job["job_id"],
                "message": f"{unit} 已有重启任务正在执行",
            }
        return 202, {"job_id": job["job_id"], "action": job["action"], "status": "running", "message": f"已提交重启 {unit}"}

    def sync_subscriptions(self, client_ip: str) -> tuple[int, dict]:
        script = (self.cfg.get("xui") or {}).get("sync_script", "")
        if not script:
            return 400, {"error": "未配置 xui.sync_script 同步脚本"}

        def runner(append_output):
            append_output(f"正在执行 {script} ...\n")
            r = subprocess.run(self.helper_cmd + ["sync-sub"], capture_output=True, text=True, timeout=50)
            data = {}
            try:
                data = json.loads(r.stdout) if r.stdout.strip() else {}
            except Exception:
                data = {"ok": False, "error": r.stdout.strip() or r.stderr.strip()}
            if data.get("stdout"):
                append_output(data["stdout"] + "\n")
            if data.get("stderr"):
                append_output(data["stderr"] + "\n")
            return {
                "ok": bool(data.get("ok")) and r.returncode == 0,
                "exit_code": r.returncode,
                "result": data,
                "error": data.get("error", "") or data.get("stderr", ""),
            }

        def on_done(job: dict):
            self.db.add_audit(
                client_ip,
                "sync_subscriptions",
                "xui",
                job["status"] == "succeeded",
                job.get("error") or "synced",
            )

        started, job = self.jobs.start_job("sync_sub", "sync_sub", runner, on_done)
        if not started:
            return 409, {"error": "job_already_running", "active_job_id": job["job_id"], "message": "同步任务正在运行"}
        return 202, {"job_id": job["job_id"], "action": "sync_sub", "status": "running", "message": "已启动订阅流量头同步"}

    def trigger_warp_heal(self, client_ip: str) -> tuple[int, dict]:
        script = (self.cfg.get("warp") or {}).get("watchdog_script", "")
        if not script:
            return 400, {"error": "未配置 warp.watchdog_script 自愈脚本"}

        def runner(append_output):
            append_output(f"正在调用 {script} ...\n")
            proc = subprocess.Popen(
                self.helper_cmd + ["warp-heal"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            assert proc.stdout is not None
            try:
                for line in proc.stdout:
                    append_output(line)
                rc = proc.wait(timeout=105)
            except subprocess.TimeoutExpired:
                proc.kill()
                append_output("\nERROR: 自愈任务超过 105s 已终止\n")
                return {"ok": False, "exit_code": 124, "error": "timeout"}

            invalidate_warp_cache()
            latest = get_warp_status(self.cfg, force=True)
            append_output(
                f"\n最新探测 -> Endpoint={latest.get('endpoint')} IPv6={latest.get('ipv6_egress')} Gemini={latest.get('gemini_cc')}\n"
            )
            return {
                "ok": rc == 0 and (bool(latest.get("gemini_ok")) or not latest.get("probe_gemini")),
                "exit_code": rc,
                "result": {
                    "endpoint": latest.get("endpoint"),
                    "ipv6_egress": latest.get("ipv6_egress"),
                    "iron_rule_1_ok": latest.get("iron_rule_1_ok"),
                    "gemini_cc": latest.get("gemini_cc"),
                    "gemini_ok": latest.get("gemini_ok"),
                },
                "error": "" if rc == 0 else f"watchdog exit_code={rc}",
            }

        def on_done(job: dict):
            res = job.get("result") or {}
            detail = f"ep={res.get('endpoint', '')} gemini={res.get('gemini_cc', '')}"
            self.db.add_audit(client_ip, "warp_heal", "warp", job["status"] == "succeeded", detail)

        started, job = self.jobs.start_job("warp_heal", "warp_heal", runner, on_done)
        if not started:
            return 409, {
                "error": "job_already_running",
                "active_job_id": job["job_id"],
                "message": "已有自愈任务正在执行",
            }
        return 202, {"job_id": job["job_id"], "action": "warp_heal", "status": "running", "message": "已启动 WARP 自愈任务"}
