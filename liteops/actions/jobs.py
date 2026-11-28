"""Bounded async job manager with in-process + filesystem anti-reentrancy locks."""
import os
import secrets
import threading
import time
from typing import Callable, Optional

try:
    import fcntl
except ImportError:
    fcntl = None  # Windows local unit test fallback

MAX_JOBS = 50
JOB_TTL_SEC = 3600
LOCK_DIR = "/run/liteops"


class JobManager:
    def __init__(self, lock_dir: str = LOCK_DIR):
        self.lock_dir = lock_dir
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}
        self._active_by_key: dict[str, str] = {}

    def start_job(
        self,
        lock_key: str,
        action: str,
        runner: Callable[[Callable[[str], None]], dict],
        on_done: Optional[Callable[[dict], None]] = None,
    ) -> tuple[bool, dict]:
        now = time.time()
        with self._lock:
            self._purge_locked(now)
            existing_id = self._active_by_key.get(lock_key)
            if existing_id and existing_id in self._jobs:
                ex = self._jobs[existing_id]
                if ex["status"] == "running":
                    return False, dict(ex)

            job_id = f"job_{action}_{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(2)}"
            job = {
                "job_id": job_id,
                "action": action,
                "lock_key": lock_key,
                "status": "running",
                "started_at": int(now),
                "finished_at": None,
                "exit_code": None,
                "output_tail": "",
                "result": None,
                "error": "",
            }
            self._jobs[job_id] = job
            self._active_by_key[lock_key] = job_id

        def append_output(chunk: str) -> None:
            with self._lock:
                j = self._jobs.get(job_id)
                if not j:
                    return
                combined = j["output_tail"] + chunk
                if len(combined) > 16384:
                    combined = combined[-16384:]
                j["output_tail"] = combined

        def worker() -> None:
            fd = None
            try:
                if fcntl is not None and self.lock_dir:
                    os.makedirs(self.lock_dir, exist_ok=True)
                    lpath = os.path.join(self.lock_dir, f"{lock_key}.lock")
                    fd = open(lpath, "w")
                    try:
                        fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        with self._lock:
                            j = self._jobs[job_id]
                            j["status"] = "failed"
                            j["finished_at"] = int(time.time())
                            j["exit_code"] = 409
                            j["error"] = "检测到同类任务正在执行，请稍后再试"
                        return

                res = runner(append_output)
                ok = bool(res.get("ok", True))
                with self._lock:
                    j = self._jobs[job_id]
                    j["status"] = "succeeded" if ok else "failed"
                    j["finished_at"] = int(time.time())
                    j["exit_code"] = int(res.get("exit_code", 0 if ok else 1))
                    j["result"] = res.get("result")
                    j["error"] = str(res.get("error", ""))
                    if res.get("output") and not j["output_tail"]:
                        j["output_tail"] = str(res["output"])[-16384:]
                    final_copy = dict(j)
            except Exception as e:
                with self._lock:
                    j = self._jobs[job_id]
                    j["status"] = "failed"
                    j["finished_at"] = int(time.time())
                    j["exit_code"] = 1
                    j["error"] = str(e)
                    final_copy = dict(j)
            finally:
                with self._lock:
                    if self._active_by_key.get(lock_key) == job_id:
                        self._active_by_key.pop(lock_key, None)
                if fd is not None:
                    try:
                        fcntl.flock(fd.fileno(), fcntl.LOCK_UN)
                    except Exception:
                        pass
                    try:
                        fd.close()
                    except Exception:
                        pass

            if on_done is not None:
                try:
                    on_done(final_copy)
                except Exception:
                    pass

        t = threading.Thread(target=worker, name=f"liteops-{job_id}", daemon=True)
        t.start()
        return True, dict(job)

    def get_job(self, job_id: str) -> Optional[dict]:
        with self._lock:
            j = self._jobs.get(job_id)
            return dict(j) if j else None

    def _purge_locked(self, now: float) -> None:
        stale = [
            jid
            for jid, j in self._jobs.items()
            if j["status"] != "running" and j["finished_at"] and (now - j["finished_at"]) > JOB_TTL_SEC
        ]
        for jid in stale:
            self._jobs.pop(jid, None)
        if len(self._jobs) >= MAX_JOBS:
            done = [j for j in self._jobs.values() if j["status"] != "running"]
            done.sort(key=lambda x: x["started_at"])
            for j in done[: max(1, len(self._jobs) - MAX_JOBS + 1)]:
                self._jobs.pop(j["job_id"], None)
