"""Unit and end-to-end integration tests for LiteOps."""
import http.client
import json
import os
import tempfile
import threading
import time
import unittest

from liteops import __version__
from liteops.actions.jobs import JobManager
from liteops.actions.ssh_ws import ws_accept_key, ws_encode_frame
from liteops.auth import AuthManager, hash_password, verify_password
from liteops.config import load_config
from liteops.db import OpsDB
from liteops.helper import is_denied_file, validate_clash_yaml
from liteops.server import create_server


class TestConfigAndAuth(unittest.TestCase):
    def test_config_deep_merge(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump({"site_title": "CustomOps", "modules": {"xui": True}}, f)
            p = f.name
        try:
            cfg = load_config(p)
            self.assertEqual(cfg["site_title"], "CustomOps")
            self.assertTrue(cfg["modules"]["xui"])
            self.assertTrue(cfg["modules"]["web_ssh"])
            self.assertFalse(cfg["modules"]["warp"])
        finally:
            os.remove(p)

    def test_scrypt_and_lockout(self):
        h = hash_password("StrongPass!123")
        self.assertTrue(verify_password("StrongPass!123", h))
        self.assertFalse(verify_password("WrongPass", h))

        am = AuthManager(h)
        for _ in range(5):
            ok, sess, _ = am.login("wrong", "203.0.113.5")
            self.assertFalse(ok)
            self.assertIsNone(sess)
        ok, _, msg = am.login("StrongPass!123", "203.0.113.5")
        self.assertFalse(ok)
        self.assertIn("锁定", msg)

        ok2, sess2, _ = am.login("StrongPass!123", "203.0.113.6")
        self.assertTrue(ok2)
        self.assertTrue(am.verify_csrf(sess2, sess2["csrf"]))
        self.assertFalse(am.verify_csrf(sess2, "bad-token"))


class TestDatabaseAndAbuseAnalytics(unittest.TestCase):
    def test_ip_abuse_detection(self):
        with tempfile.TemporaryDirectory() as td:
            db = OpsDB(os.path.join(td, "test.db"))
            now = int(time.time())
            db.upsert_geo({"ip": "203.0.113.11", "country": "CN", "region": "Shanghai", "city": "Shanghai", "isp": "ISP-A"})
            db.upsert_geo({"ip": "198.51.100.22", "country": "CN", "region": "Guangdong", "city": "Shenzhen", "isp": "ISP-B"})

            db.record_user_ip_snapshot([{"email": "bob", "up": 1000, "down": 2000, "active_ips": ["203.0.113.11"]}], now_ts=now - 120)
            db.record_user_ip_snapshot(
                [{"email": "bob", "up": 5000, "down": 12000, "active_ips": ["203.0.113.11", "198.51.100.22"]}],
                now_ts=now - 60,
            )

            res = db.get_user_ip_analytics("24h", "all", known_emails=["alice", "bob"])
            summary = {u["email"]: u for u in res["abuse_summary"]}
            self.assertEqual(summary["alice"]["risk_level"], "ok")
            self.assertEqual(summary["bob"]["risk_level"], "high")
            self.assertEqual(summary["bob"]["max_concurrent_ips"], 2)


class TestHelperAndJobs(unittest.TestCase):
    def test_secret_denylist(self):
        cfg = load_config("")
        self.assertTrue(is_denied_file("/etc/shadow", cfg))
        self.assertTrue(is_denied_file("/etc/liteops/config.json", cfg))
        self.assertTrue(is_denied_file("/etc/ssl/private/server.key", cfg))
        self.assertTrue(is_denied_file("/root/.ssh/id_ed25519", cfg))
        self.assertFalse(is_denied_file("/etc/nginx/nginx.conf", cfg))

    def test_clash_validation(self):
        good = "ipv6: false\nproxy-groups:\n  - name: Proxy\nrules:\n  - MATCH,Proxy\n"
        ok, errs, _ = validate_clash_yaml(good, require_ipv6_false=True)
        self.assertTrue(ok, errs)

        bad_v6 = "ipv6: true\nproxy-groups:\n  - name: Proxy\nrules:\n  - MATCH,Proxy\n"
        ok2, errs2, _ = validate_clash_yaml(bad_v6, require_ipv6_false=True)
        # If PyYAML is installed, ipv6: true must fail
        try:
            import yaml  # noqa: F401
            self.assertFalse(ok2)
            self.assertTrue(any("ipv6" in e for e in errs2))
        except ImportError:
            pass

    def test_job_anti_reentrancy(self):
        jm = JobManager(lock_dir="")
        gate = threading.Event()

        def slow_runner(append):
            append("working\n")
            gate.wait(2.0)
            return {"ok": True, "exit_code": 0}

        started1, job1 = jm.start_job("test_lock", "demo", slow_runner)
        started2, job2 = jm.start_job("test_lock", "demo", slow_runner)
        self.assertTrue(started1)
        self.assertFalse(started2)
        self.assertEqual(job1["job_id"], job2["job_id"])
        gate.set()
        time.sleep(0.15)
        done = jm.get_job(job1["job_id"])
        self.assertEqual(done["status"], "succeeded")

    def test_ws_helpers(self):
        self.assertEqual(ws_accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
        frame = ws_encode_frame(1, b"hello")
        self.assertEqual(frame[:2], b"\x81\x05")
        self.assertEqual(frame[2:], b"hello")


class TestDemoServerEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cfg = load_config("")
        cfg["site_title"] = "LiteOps Test"
        cfg["base_path"] = ""
        cls.httpd, cls.app = create_server(cfg, demo_mode=True, host="127.0.0.1", port=0)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _req(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        hdrs = dict(headers or {})
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        data = json.loads(raw.decode("utf-8")) if resp.getheader("Content-Type", "").startswith("application/json") else raw
        resp_headers = dict(resp.getheaders())
        conn.close()
        return resp.status, data, resp_headers

    def test_auth_and_demo_endpoints(self):
        st, data, _ = self._req("GET", "/api/v1/health")
        self.assertEqual(st, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(data["demo"])

        st, _, _ = self._req("GET", "/api/v1/metrics/live")
        self.assertEqual(st, 401)

        st, login_data, hdrs = self._req("POST", "/api/v1/auth/login", {"password": "demo"})
        self.assertEqual(st, 200)
        self.assertTrue(login_data["ok"])
        csrf = login_data["csrf_token"]
        cookie = hdrs["Set-Cookie"].split(";", 1)[0]
        auth_h = {"Cookie": cookie}

        st, me, _ = self._req("GET", "/api/v1/auth/me", headers=auth_h)
        self.assertEqual(st, 200)
        self.assertTrue(me["authenticated"])
        self.assertEqual(me["version"], __version__)

        st, live, _ = self._req("GET", "/api/v1/metrics/live", headers=auth_h)
        self.assertEqual(st, 200)
        self.assertEqual(live["hostname"], "demo-vps-01")

        st, users, _ = self._req("GET", "/api/v1/users", headers=auth_h)
        self.assertEqual(st, 200)
        self.assertEqual(len(users["users"]), 3)

        st, shadow, _ = self._req("GET", "/api/v1/files/content?path=/etc/shadow", headers=auth_h)
        self.assertEqual(st, 200)
        self.assertFalse(shadow["ok"])

        # Missing CSRF must fail with 403
        st, _, _ = self._req("POST", "/api/v1/users/sample-now", {}, headers=auth_h)
        self.assertEqual(st, 403)

        # Valid CSRF succeeds
        st, sample_res, _ = self._req("POST", "/api/v1/users/sample-now", {}, headers={**auth_h, "X-CSRF-Token": csrf})
        self.assertEqual(st, 200)
        self.assertTrue(sample_res["ok"])

        # Abuse alert acknowledge / exempt / restore lifecycle
        st, ana0, _ = self._req("GET", "/api/v1/users/analytics", headers=auth_h)
        self.assertEqual(st, 200)
        bob0 = next(x for x in ana0["abuse_summary"] if x["email"] == "bob")
        self.assertEqual(bob0["risk_level"], "high")
        self.assertFalse(bob0["suppressed"])

        # Missing CSRF must fail
        st, _, _ = self._req("POST", "/api/v1/users/abuse-ack", {"email": "bob", "action": "ack_24h"}, headers=auth_h)
        self.assertEqual(st, 403)

        # Acknowledge 24h suppresses effective risk_level while keeping raw_risk_level
        st, ack_res, _ = self._req(
            "POST",
            "/api/v1/users/abuse-ack",
            {"email": "bob", "action": "ack_24h"},
            headers={**auth_h, "X-CSRF-Token": csrf},
        )
        self.assertEqual(st, 200)
        self.assertTrue(ack_res["ok"])
        st, ana1, _ = self._req("GET", "/api/v1/users/analytics", headers=auth_h)
        bob1 = next(x for x in ana1["abuse_summary"] if x["email"] == "bob")
        self.assertEqual(bob1["risk_level"], "ok")
        self.assertEqual(bob1["raw_risk_level"], "high")
        self.assertTrue(bob1["suppressed"])
        self.assertEqual(bob1["ack_mode"], "ack_24h")

        # Permanent exempt
        st, ex_res, _ = self._req(
            "POST",
            "/api/v1/users/abuse-ack",
            {"email": "bob", "action": "exempt"},
            headers={**auth_h, "X-CSRF-Token": csrf},
        )
        self.assertEqual(st, 200)
        self.assertTrue(ex_res["ok"])
        st, ana2, _ = self._req("GET", "/api/v1/users/analytics", headers=auth_h)
        bob2 = next(x for x in ana2["abuse_summary"] if x["email"] == "bob")
        self.assertEqual(bob2["ack_mode"], "exempt")
        self.assertTrue(bob2["suppressed"])

        # Restore detection
        st, rst_res, _ = self._req(
            "POST",
            "/api/v1/users/abuse-ack",
            {"email": "bob", "action": "restore"},
            headers={**auth_h, "X-CSRF-Token": csrf},
        )
        self.assertEqual(st, 200)
        self.assertTrue(rst_res["ok"])
        st, ana3, _ = self._req("GET", "/api/v1/users/analytics", headers=auth_h)
        bob3 = next(x for x in ana3["abuse_summary"] if x["email"] == "bob")
        self.assertEqual(bob3["risk_level"], "high")
        self.assertFalse(bob3["suppressed"])


class TestAbuseAckPersistence(unittest.TestCase):
    def test_sqlite_abuse_ack_and_config_exempt(self):
        with tempfile.TemporaryDirectory() as td:
            db = OpsDB(os.path.join(td, "ops.db"))
            now = int(time.time())
            db.upsert_geo({"ip": "203.0.113.10", "country": "China", "region": "Shanghai", "city": "Shanghai", "isp": "ISP-A"})
            db.upsert_geo({"ip": "198.51.100.20", "country": "China", "region": "Guangdong", "city": "Shenzhen", "isp": "ISP-B"})
            db.record_user_ip_snapshot([{"email": "alice", "up": 1000, "down": 2000, "active_ips": ["203.0.113.10"]}], now_ts=now - 120)
            db.record_user_ip_snapshot(
                [{"email": "alice", "up": 5000, "down": 12000, "active_ips": ["203.0.113.10", "198.51.100.20"]}],
                now_ts=now - 60,
            )

            a0 = db.get_user_ip_analytics("24h", "all", known_emails=["alice"])
            u0 = next(x for x in a0["abuse_summary"] if x["email"] == "alice")
            self.assertEqual(u0["risk_level"], "high")
            self.assertEqual(u0["raw_risk_level"], "high")
            self.assertFalse(u0["suppressed"])

            # 24h ack suppresses alert
            db.set_abuse_ack("alice", "ack_24h", now + 3600)
            a1 = db.get_user_ip_analytics("24h", "all", known_emails=["alice"])
            u1 = next(x for x in a1["abuse_summary"] if x["email"] == "alice")
            self.assertEqual(u1["risk_level"], "ok")
            self.assertEqual(u1["raw_risk_level"], "high")
            self.assertTrue(u1["suppressed"])
            self.assertEqual(u1["ack_mode"], "ack_24h")

            # Expired ack automatically clears
            db.set_abuse_ack("alice", "ack_24h", now - 10)
            a2 = db.get_user_ip_analytics("24h", "all", known_emails=["alice"])
            u2 = next(x for x in a2["abuse_summary"] if x["email"] == "alice")
            self.assertEqual(u2["risk_level"], "high")
            self.assertFalse(u2["suppressed"])

            # Static config exemption overrides without DB row
            a3 = db.get_user_ip_analytics("24h", "all", known_emails=["alice"], exempt_emails=["alice"])
            u3 = next(x for x in a3["abuse_summary"] if x["email"] == "alice")
            self.assertEqual(u3["risk_level"], "ok")
            self.assertTrue(u3["suppressed"])
            self.assertEqual(u3["ack_mode"], "config_exempt")

            # Permanent DB exempt and clear
            db.set_abuse_ack("alice", "exempt", 0)
            a4 = db.get_user_ip_analytics("24h", "all", known_emails=["alice"])
            u4 = next(x for x in a4["abuse_summary"] if x["email"] == "alice")
            self.assertEqual(u4["ack_mode"], "exempt")
            self.assertTrue(u4["suppressed"])
            db.clear_abuse_ack("alice")
            a5 = db.get_user_ip_analytics("24h", "all", known_emails=["alice"])
            u5 = next(x for x in a5["abuse_summary"] if x["email"] == "alice")
            self.assertEqual(u5["risk_level"], "high")
            self.assertFalse(u5["suppressed"])


class TestCookieAdaptability(unittest.TestCase):
    def test_loopback_vs_reverse_proxy_cookies(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = load_config("")
            cfg["base_path"] = "admin"
            cfg["secure_cookie"] = True
            cfg["db_path"] = os.path.join(td, "prod.db")
            cfg["password_hash"] = hash_password("ProdPass!123")
            httpd, _ = create_server(cfg, demo_mode=False, host="127.0.0.1", port=0)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
            t.start()
            try:
                # 1. Direct loopback (SSH tunnel): Path=/ and no Secure flag
                c1 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                c1.request("POST", "/api/v1/auth/login", body=json.dumps({"password": "ProdPass!123"}), headers={"Content-Type": "application/json", "Host": f"127.0.0.1:{port}"})
                r1 = c1.getresponse()
                r1.read()
                sc1 = r1.getheader("Set-Cookie") or ""
                c1.close()
                self.assertEqual(r1.status, 200)
                self.assertIn("Path=/;", sc1)
                self.assertNotIn("Secure", sc1)

                # 2. Behind HTTPS reverse proxy: strict Path=/admin/ and Secure flag
                c2 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                c2.request(
                    "POST",
                    "/api/v1/auth/login",
                    body=json.dumps({"password": "ProdPass!123"}),
                    headers={
                        "Content-Type": "application/json",
                        "Host": "ops.example.com",
                        "X-Forwarded-Proto": "https",
                        "X-Real-IP": "203.0.113.20",
                    },
                )
                r2 = c2.getresponse()
                r2.read()
                sc2 = r2.getheader("Set-Cookie") or ""
                c2.close()
                self.assertEqual(r2.status, 200)
                self.assertIn("Path=/admin/;", sc2)
                self.assertIn("Secure", sc2)
            finally:
                httpd.shutdown()
                httpd.server_close()


class TestWarpWatchdogExtra(unittest.TestCase):
    def test_replace_endpoint_preserves_ipv6(self):
        import importlib.util

        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        script_path = os.path.join(repo_root, "extras", "warp-gemini-watchdog.py")
        spec = importlib.util.spec_from_file_location("warp_watchdog", script_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        sample = (
            "[Interface]\n"
            "Address = 172.16.0.2/32\n"
            "Address = 2606:4700:110:8a00::1/128\n"
            "[Peer]\n"
            "Endpoint = 162.159.192.1:2408\n"
            "[Socks5]\n"
            "BindAddress = 127.0.0.1:40000\n"
        )
        self.assertEqual(mod.get_current_endpoint(sample), "162.159.192.1:2408")
        updated = mod.replace_endpoint(sample, "162.159.195.1:2408")
        self.assertEqual(mod.get_current_endpoint(updated), "162.159.195.1:2408")
        self.assertIn("2606:4700:110:8a00::1/128", updated)
        self.assertIn("BindAddress = 127.0.0.1:40000", updated)
        with self.assertRaises(ValueError):
            mod.replace_endpoint("[Interface]\nAddress = 172.16.0.2/32\n", "162.159.195.1:2408")


if __name__ == "__main__":
    unittest.main()
