"""Authentication, scrypt password verification, session store, and per-IP brute-force lockout."""
import base64
import hashlib
import hmac
import secrets
import threading
import time
from typing import Optional

IDLE_TIMEOUT_SEC = 2 * 3600
MAX_SESSION_LIFETIME_SEC = 12 * 3600
MAX_ACTIVE_SESSIONS = 32
FAIL_WINDOW_SEC = 10 * 60
MAX_FAIL_ATTEMPTS = 5
LOCKOUT_SEC = 15 * 60


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    """Return 'scrypt$<b64salt>$<b64dk>' using Python stdlib hashlib.scrypt."""
    if salt is None:
        salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return "scrypt$%s$%s" % (
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(dk).decode("ascii"),
    )


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, b64_salt, b64_dk = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(b64_salt.encode("ascii"))
        expected = base64.b64decode(b64_dk.encode("ascii"))
        candidate = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected))
        return hmac.compare_digest(candidate, expected)
    except Exception:
        return False


class AuthManager:
    def __init__(self, password_hash: str, cookie_name: str = "liteops_sid", cookie_path: str = "/admin/"):
        self.password_hash = password_hash
        self.cookie_name = cookie_name
        self.cookie_path = cookie_path
        self._lock = threading.Lock()
        self._sessions: dict[str, dict] = {}
        self._failures: dict[str, list[float]] = {}
        self._lockouts: dict[str, float] = {}

    def check_lockout(self, ip: str) -> int:
        now = time.time()
        with self._lock:
            until = self._lockouts.get(ip, 0.0)
            if until > now:
                return int(until - now) + 1
            if ip in self._lockouts:
                del self._lockouts[ip]
            return 0

    def record_failure(self, ip: str) -> tuple[int, int]:
        now = time.time()
        with self._lock:
            hist = [t for t in self._failures.get(ip, []) if now - t <= FAIL_WINDOW_SEC]
            hist.append(now)
            self._failures[ip] = hist
            if len(self._failures) > 2048:
                stale = [k for k, v in self._failures.items() if not v or now - v[-1] > FAIL_WINDOW_SEC]
                for k in stale:
                    self._failures.pop(k, None)
            if len(hist) >= MAX_FAIL_ATTEMPTS:
                self._lockouts[ip] = now + LOCKOUT_SEC
                self._failures.pop(ip, None)
                return len(hist), LOCKOUT_SEC
            return len(hist), 0

    def clear_failures(self, ip: str) -> None:
        with self._lock:
            self._failures.pop(ip, None)
            self._lockouts.pop(ip, None)

    def login(self, password: str, ip: str) -> tuple[bool, Optional[dict], str]:
        rem = self.check_lockout(ip)
        if rem > 0:
            return False, None, f"登录失败次数过多，已临时锁定 {rem} 秒"
        if not password or not verify_password(password, self.password_hash):
            cnt, locked = self.record_failure(ip)
            if locked > 0:
                return False, None, f"密码错误，已连续失败 {cnt} 次，IP 已锁定 15 分钟"
            left = MAX_FAIL_ATTEMPTS - cnt
            return False, None, f"密码错误（剩余 {left} 次尝试）"

        self.clear_failures(ip)
        now = time.time()
        sid = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)
        session = {"sid": sid, "csrf": csrf, "ip": ip, "created": now, "last_seen": now}
        with self._lock:
            self._purge_expired_locked(now)
            if len(self._sessions) >= MAX_ACTIVE_SESSIONS:
                oldest = min(self._sessions.items(), key=lambda kv: kv[1]["last_seen"])[0]
                self._sessions.pop(oldest, None)
            self._sessions[sid] = session
        return True, session, "ok"

    def get_session(self, sid: Optional[str]) -> Optional[dict]:
        if not sid:
            return None
        now = time.time()
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess:
                return None
            if now - sess["created"] > MAX_SESSION_LIFETIME_SEC or now - sess["last_seen"] > IDLE_TIMEOUT_SEC:
                self._sessions.pop(sid, None)
                return None
            sess["last_seen"] = now
            return dict(sess)

    def logout(self, sid: Optional[str]) -> None:
        if not sid:
            return
        with self._lock:
            self._sessions.pop(sid, None)

    def verify_csrf(self, session: dict, header_token: Optional[str]) -> bool:
        if not session or not header_token:
            return False
        return hmac.compare_digest(session.get("csrf", ""), header_token.strip())

    def make_set_cookie(self, sid: str, secure: bool = True, path: Optional[str] = None) -> str:
        cpath = path or self.cookie_path
        parts = [
            f"{self.cookie_name}={sid}",
            f"Path={cpath}",
            "HttpOnly",
            "SameSite=Strict",
            f"Max-Age={MAX_SESSION_LIFETIME_SEC}",
        ]
        if secure:
            parts.append("Secure")
        return "; ".join(parts)

    def make_clear_cookie(self, secure: bool = True, path: Optional[str] = None) -> str:
        cpath = path or self.cookie_path
        parts = [
            f"{self.cookie_name}=",
            f"Path={cpath}",
            "HttpOnly",
            "SameSite=Strict",
            "Max-Age=0",
        ]
        if secure:
            parts.append("Secure")
        return "; ".join(parts)

    def _purge_expired_locked(self, now: float) -> None:
        expired = [
            k
            for k, v in self._sessions.items()
            if now - v["created"] > MAX_SESSION_LIFETIME_SEC or now - v["last_seen"] > IDLE_TIMEOUT_SEC
        ]
        for k in expired:
            self._sessions.pop(k, None)
