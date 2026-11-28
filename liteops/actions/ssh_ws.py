"""
Pure Python 3 stdlib RFC 6455 WebSocket + PTY OpenSSH Terminal Manager.
Runs /usr/bin/ssh as unprivileged 'liteops' user so sshd enforces real SSH auth natively.
Includes an interactive demo shell for `--demo` local preview mode.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import select
import signal
import socket
import struct
import subprocess
import threading
import time
from typing import Optional

try:
    import fcntl
    import pty
    import termios
except ImportError:
    fcntl = None
    pty = None
    termios = None

from liteops.db import OpsDB

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_CONCURRENT_SSH = 2
TICKET_TTL_SEC = 30
IDLE_TIMEOUT_SEC = 15 * 60

HOST_RE = re.compile(r"^[a-zA-Z0-9.\-:]{1,128}$")
USER_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")

DEMO_COMMANDS = {
    "help": "Available demo commands: uname -a, free -m, df -h, uptime, ss -tulnp, nginx -t, systemctl status, ls, whoami, clear, exit\r\n",
    "whoami": "root\r\n",
    "hostname": "demo-vps-01\r\n",
    "uname -a": "Linux demo-vps-01 6.12.95+deb12-amd64 #1 SMP PREEMPT_DYNAMIC x86_64 GNU/Linux\r\n",
    "uptime": " 04:22:18 up 14 days,  6:23,  1 user,  load average: 0.19, 0.24, 0.21\r\n",
    "free -m": (
        "               total        used        free      shared  buff/cache   available\r\n"
        "Mem:             967         318         182          12         467         649\r\n"
        "Swap:            512           8         504\r\n"
    ),
    "df -h": (
        "Filesystem      Size  Used Avail Use% Mounted on\r\n"
        "/dev/vda1        15G  2.4G   13G  16% /\r\n"
        "tmpfs           484M     0  484M   0% /dev/shm\r\n"
    ),
    "nginx -t": (
        "nginx: the configuration file /etc/nginx/nginx.conf syntax is ok\r\n"
        "nginx: configuration file /etc/nginx/nginx.conf test is successful\r\n"
    ),
    "ls": "backup  docker-notes.txt  scripts\r\n",
    "ss -tulnp": (
        "Netid State  Recv-Q Send-Q Local Address:Port  Peer Address:Port Process\r\n"
        "udp   UNCONN 0      0            *:34567            *:*     users:((\"xray\",pid=1438,fd=7))\r\n"
        "tcp   LISTEN 0      128  127.0.0.1:40000      0.0.0.0:*     users:((\"wireproxy\",pid=1592,fd=3))\r\n"
        "tcp   LISTEN 0      511    0.0.0.0:8443       0.0.0.0:*     users:((\"nginx\",pid=912,fd=11))\r\n"
        "tcp   LISTEN 0      5    127.0.0.1:18443      0.0.0.0:*     users:((\"python3\",pid=2104,fd=4))\r\n"
        "tcp   LISTEN 0      128    0.0.0.0:22         0.0.0.0:*     users:((\"sshd\",pid=602,fd=3))\r\n"
        "tcp   LISTEN 0      4096         *:443              *:*     users:((\"xray\",pid=1438,fd=6))\r\n"
    ),
    "systemctl status": (
        "● liteops.service - LiteOps Lightweight VPS Console\r\n"
        "     Loaded: loaded (/etc/systemd/system/liteops.service; enabled)\r\n"
        "     Active: active (running) since Sat 2026-11-28 00:12:04 JST\r\n"
        "     Memory: 24.6M (high: 110.0M max: 140.0M)\r\n"
    ),
}


def ws_accept_key(key: str) -> str:
    digest = hashlib.sha1((key.strip() + WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def ws_encode_frame(opcode: int, payload: bytes) -> bytes:
    header = bytearray([0x80 | (opcode & 0x0F)])
    n = len(payload)
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    return bytes(header) + payload


def _recv_exact(sock: socket.socket, n: int) -> Optional[bytes]:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def ws_read_frame(sock: socket.socket) -> Optional[tuple[int, bytes]]:
    hdr = _recv_exact(sock, 2)
    if not hdr:
        return None
    b1, b2 = hdr[0], hdr[1]
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        ext = _recv_exact(sock, 2)
        if not ext:
            return None
        length = struct.unpack("!H", ext)[0]
    elif length == 127:
        ext = _recv_exact(sock, 8)
        if not ext:
            return None
        length = struct.unpack("!Q", ext)[0]
    if length > 256 * 1024:
        return None
    mask = _recv_exact(sock, 4) if masked else None
    payload = _recv_exact(sock, length) if length else b""
    if payload is None:
        return None
    if mask:
        payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    return opcode, payload


def _set_winsize(fd: int, rows: int, cols: int) -> None:
    if fcntl is None or termios is None:
        return
    r = max(10, min(120, int(rows)))
    c = max(30, min(260, int(cols)))
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", r, c, 0, 0))
    except OSError:
        pass


class SshManager:
    def __init__(self, db: OpsDB, demo_mode: bool = False):
        self.db = db
        self.demo_mode = demo_mode
        self._lock = threading.Lock()
        self._tickets: dict[str, dict] = {}
        self._active_count = 0

    def create_ticket(self, host: str, port: int, username: str, client_ip: str) -> tuple[int, dict]:
        host = (host or "127.0.0.1").strip()
        username = (username or "root").strip()
        try:
            port = int(port or 22)
        except (ValueError, TypeError):
            return 400, {"error": "端口格式无效"}
        if not HOST_RE.match(host) or host.startswith("-"):
            return 400, {"error": "主机地址格式无效"}
        if not USER_RE.match(username) or username.startswith("-"):
            return 400, {"error": "用户名格式无效"}
        if not (1 <= port <= 65535):
            return 400, {"error": "端口必须在 1-65535 之间"}

        now = time.time()
        with self._lock:
            self._purge_tickets_locked(now)
            if self._active_count >= MAX_CONCURRENT_SSH:
                return 429, {"error": f"当前已有 {self._active_count} 个活跃终端会话（上限 {MAX_CONCURRENT_SSH} 个）"}
            ticket = secrets.token_urlsafe(24)
            self._tickets[ticket] = {
                "host": host,
                "port": port,
                "username": username,
                "ip": client_ip,
                "expires": now + TICKET_TTL_SEC,
            }
        return 200, {"ok": True, "ticket": ticket, "target": f"{username}@{host}:{port}"}

    def consume_ticket(self, ticket: str, client_ip: str) -> Optional[dict]:
        now = time.time()
        with self._lock:
            self._purge_tickets_locked(now)
            info = self._tickets.pop(ticket, None)
            if not info or info["expires"] < now:
                return None
            if info["ip"] != client_ip:
                return None
            if self._active_count >= MAX_CONCURRENT_SSH:
                return None
            self._active_count += 1
            return info

    def release_slot(self) -> None:
        with self._lock:
            self._active_count = max(0, self._active_count - 1)

    def active_sessions(self) -> int:
        with self._lock:
            return self._active_count

    def _purge_tickets_locked(self, now: float) -> None:
        stale = [k for k, v in self._tickets.items() if v["expires"] < now]
        for k in stale:
            self._tickets.pop(k, None)

    def _send_ws_output(self, sock: socket.socket, text: str) -> None:
        msg = json.dumps({"type": "output", "data": text}).encode("utf-8")
        sock.sendall(ws_encode_frame(1, msg))

    def _handle_demo_session(self, sock: socket.socket, info: dict) -> None:
        prompt = f"\x1b[32m{info['username']}@demo-vps-01\x1b[0m:\x1b[34m~\x1b[0m# "
        try:
            self._send_ws_output(
                sock,
                "Connected to demo-vps-01 (LiteOps Demo Shell, RFC 5737 sandbox).\r\n"
                "Type 'help', 'free -m', 'ss -tulnp', 'nginx -t', or click any shortcut above.\r\n\r\n"
                + prompt,
            )
            line_buf = ""
            while True:
                rlist, _, _ = select.select([sock], [], [], 1.0)
                if not rlist:
                    continue
                frame = ws_read_frame(sock)
                if frame is None:
                    break
                opcode, payload = frame
                if opcode == 8:
                    try:
                        sock.sendall(ws_encode_frame(8, b"\x03\xe8"))
                    except OSError:
                        pass
                    break
                elif opcode == 9:
                    sock.sendall(ws_encode_frame(10, payload))
                elif opcode == 1:
                    try:
                        obj = json.loads(payload.decode("utf-8", "replace"))
                    except Exception:
                        continue
                    if obj.get("type") != "input":
                        continue
                    data = str(obj.get("data", ""))
                    for ch in data:
                        if ch in ("\r", "\n"):
                            cmd = line_buf.strip()
                            line_buf = ""
                            self._send_ws_output(sock, "\r\n")
                            if cmd == "exit":
                                self._send_ws_output(sock, "logout\r\n")
                                sock.sendall(ws_encode_frame(1, json.dumps({"type": "exit", "code": 0}).encode("utf-8")))
                                sock.sendall(ws_encode_frame(8, b"\x03\xe8"))
                                return
                            elif cmd == "clear":
                                self._send_ws_output(sock, "\x1b[2J\x1b[H" + prompt)
                                continue
                            elif cmd:
                                out = DEMO_COMMANDS.get(cmd)
                                if out is None:
                                    if cmd.startswith("free") and "df" in cmd:
                                        out = DEMO_COMMANDS["free -m"] + "\r\n" + DEMO_COMMANDS["df -h"]
                                    elif "systemctl" in cmd:
                                        out = DEMO_COMMANDS["systemctl status"]
                                    elif "tail" in cmd and "watchdog" in cmd:
                                        out = (
                                            "[2026-11-28 03:30:09] HEALED: switched 162.159.192.1:2408 -> 162.159.192.5:2408 (gemini_cc=JPN)\r\n"
                                            "[2026-11-28 04:00:02] OK: ep=162.159.192.5:2408 ip=2001:db8:bac5:4303::1cc gemini_cc=JPN\r\n"
                                        )
                                    else:
                                        out = f"-bash: {cmd.split()[0]}: demo shell supports 'help', 'free -m', 'df -h', 'ss -tulnp', 'nginx -t'\r\n"
                                self._send_ws_output(sock, out)
                            self._send_ws_output(sock, prompt)
                        elif ch == "\x03":
                            line_buf = ""
                            self._send_ws_output(sock, "^C\r\n" + prompt)
                        elif ch == "\x0c":
                            self._send_ws_output(sock, "\x1b[2J\x1b[H" + prompt + line_buf)
                        elif ch in ("\x7f", "\b"):
                            if line_buf:
                                line_buf = line_buf[:-1]
                                self._send_ws_output(sock, "\b \b")
                        elif ord(ch) >= 32:
                            line_buf += ch
                            self._send_ws_output(sock, ch)
        except OSError:
            pass

    def handle_ws_session(
        self,
        sock: socket.socket,
        ws_key: str,
        info: dict,
        cols: int = 100,
        rows: int = 30,
    ) -> None:
        target = f"{info['username']}@{info['host']}:{info['port']}"
        self.db.add_audit(info["ip"], "web_ssh_open", target, True, f"{cols}x{rows}")

        accept = ws_accept_key(ws_key)
        handshake = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        ).encode("ascii")
        sock.sendall(handshake)

        if self.demo_mode:
            try:
                self._handle_demo_session(sock, info)
            finally:
                self.release_slot()
                self.db.add_audit(info["ip"], "web_ssh_close", target, True, "demo_closed")
            return

        if pty is None:
            self._send_ws_output(sock, "PTY unavailable on this OS\r\n")
            sock.sendall(ws_encode_frame(8, b"\x03\xe8"))
            self.release_slot()
            return

        master_fd, slave_fd = pty.openpty()
        _set_winsize(master_fd, rows, cols)
        env = dict(os.environ)
        env["TERM"] = "xterm-256color"
        env["LANG"] = "C.UTF-8"

        argv = [
            "/usr/bin/ssh",
            "-tt",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-o",
            "UserKnownHostsFile=/tmp/liteops_known_hosts",
            "-o",
            "ConnectTimeout=10",
            "-o",
            "ServerAliveInterval=30",
            "-o",
            "ServerAliveCountMax=3",
            "-p",
            str(info["port"]),
            f"{info['username']}@{info['host']}",
        ]

        def _attach_ctty() -> None:
            os.setsid()
            if fcntl is not None and termios is not None:
                fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)

        proc = None
        try:
            proc = subprocess.Popen(
                argv,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                env=env,
                preexec_fn=_attach_ctty,
                close_fds=True,
            )
            os.close(slave_fd)
            slave_fd = -1

            last_activity = time.monotonic()
            sock.setblocking(True)

            while True:
                if proc.poll() is not None:
                    while True:
                        rlist, _, _ = select.select([master_fd], [], [], 0.05)
                        if not rlist:
                            break
                        try:
                            chunk = os.read(master_fd, 4096)
                            if not chunk:
                                break
                            self._send_ws_output(sock, chunk.decode("utf-8", "replace"))
                        except OSError:
                            break
                    break

                if time.monotonic() - last_activity > IDLE_TIMEOUT_SEC:
                    try:
                        self._send_ws_output(sock, "\r\n[会话闲置超过 15 分钟，已自动断开]\r\n")
                    except OSError:
                        pass
                    break

                rlist, _, _ = select.select([sock, master_fd], [], [], 0.5)
                if master_fd in rlist:
                    try:
                        chunk = os.read(master_fd, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    last_activity = time.monotonic()
                    try:
                        self._send_ws_output(sock, chunk.decode("utf-8", "replace"))
                    except OSError:
                        break

                if sock in rlist:
                    frame = ws_read_frame(sock)
                    if frame is None:
                        break
                    opcode, payload = frame
                    last_activity = time.monotonic()
                    if opcode == 8:
                        try:
                            sock.sendall(ws_encode_frame(8, b"\x03\xe8"))
                        except OSError:
                            pass
                        break
                    elif opcode == 9:
                        try:
                            sock.sendall(ws_encode_frame(10, payload))
                        except OSError:
                            pass
                    elif opcode == 1:
                        try:
                            obj = json.loads(payload.decode("utf-8", "replace"))
                            mtype = obj.get("type")
                            if mtype == "input":
                                data = str(obj.get("data", ""))
                                if data:
                                    os.write(master_fd, data.encode("utf-8"))
                            elif mtype == "resize":
                                _set_winsize(master_fd, obj.get("rows", 30), obj.get("cols", 100))
                        except Exception:
                            pass

            exit_msg = json.dumps({"type": "exit", "code": proc.poll() if proc else 0}).encode("utf-8")
            try:
                sock.sendall(ws_encode_frame(1, exit_msg))
                sock.sendall(ws_encode_frame(8, b"\x03\xe8"))
            except OSError:
                pass
        finally:
            if slave_fd >= 0:
                try:
                    os.close(slave_fd)
                except OSError:
                    pass
            try:
                os.close(master_fd)
            except OSError:
                pass
            if proc is not None and proc.poll() is None:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                    proc.wait(timeout=2)
                except Exception:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                        proc.wait(timeout=1)
                    except Exception:
                        pass
            self.release_slot()
            self.db.add_audit(info["ip"], "web_ssh_close", target, True, "closed")
