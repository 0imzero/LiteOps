"""Lightweight SQLite WAL store for metrics history, audit logs, GeoIP cache, and per-IP traffic/abuse tracking."""
import os
import sqlite3
import threading
import time
from typing import Optional

DEFAULT_DB_PATH = "/var/lib/liteops/ops.db"


class OpsDB:
    def __init__(self, path: str = DEFAULT_DB_PATH):
        self.path = path
        self._lock = threading.Lock()
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=5.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        con.execute("PRAGMA busy_timeout=5000")
        return con

    def _init_schema(self) -> None:
        with self._lock:
            con = self._connect()
            try:
                con.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS metrics_history (
                        ts INTEGER PRIMARY KEY,
                        cpu_pct REAL NOT NULL,
                        steal_pct REAL NOT NULL DEFAULT 0,
                        mem_used_mb REAL NOT NULL,
                        mem_avail_mb REAL NOT NULL,
                        disk_pct REAL NOT NULL,
                        load1 REAL NOT NULL,
                        net_rx_bps REAL NOT NULL DEFAULT 0,
                        net_tx_bps REAL NOT NULL DEFAULT 0,
                        warp_ok INTEGER NOT NULL DEFAULT 0,
                        gemini_cc TEXT NOT NULL DEFAULT '',
                        svc_ok_count INTEGER NOT NULL DEFAULT 0
                    );
                    CREATE TABLE IF NOT EXISTS audit_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts INTEGER NOT NULL,
                        ip TEXT NOT NULL,
                        action TEXT NOT NULL,
                        target TEXT NOT NULL DEFAULT '',
                        ok INTEGER NOT NULL DEFAULT 1,
                        detail TEXT NOT NULL DEFAULT ''
                    );
                    CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_logs(ts DESC);

                    CREATE TABLE IF NOT EXISTS ip_geo_cache (
                        ip TEXT PRIMARY KEY,
                        country TEXT NOT NULL DEFAULT '',
                        region TEXT NOT NULL DEFAULT '',
                        city TEXT NOT NULL DEFAULT '',
                        isp TEXT NOT NULL DEFAULT '',
                        asn TEXT NOT NULL DEFAULT '',
                        updated_at INTEGER NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS user_traffic_state (
                        email TEXT PRIMARY KEY,
                        last_up INTEGER NOT NULL DEFAULT 0,
                        last_down INTEGER NOT NULL DEFAULT 0,
                        updated_at INTEGER NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS user_ip_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts INTEGER NOT NULL,
                        email TEXT NOT NULL,
                        ip TEXT NOT NULL,
                        delta_up INTEGER NOT NULL DEFAULT 0,
                        delta_down INTEGER NOT NULL DEFAULT 0,
                        concurrent_ips INTEGER NOT NULL DEFAULT 1
                    );
                    CREATE INDEX IF NOT EXISTS idx_uie_ts ON user_ip_events(ts DESC);
                    CREATE INDEX IF NOT EXISTS idx_uie_email_ts ON user_ip_events(email, ts DESC);

                    CREATE TABLE IF NOT EXISTS abuse_acks (
                        email TEXT PRIMARY KEY,
                        mode TEXT NOT NULL,
                        until_ts INTEGER NOT NULL DEFAULT 0,
                        updated_at INTEGER NOT NULL
                    );
                    """
                )
                con.commit()
            finally:
                con.close()

    def last_metric_ts(self) -> int:
        with self._lock:
            con = self._connect()
            try:
                r = con.execute("SELECT MAX(ts) AS m FROM metrics_history").fetchone()
                return int(r["m"] or 0) if r else 0
            finally:
                con.close()

    def record_metric(self, row: dict) -> None:
        now = int(row.get("ts") or time.time())
        cutoff = now - 30 * 86400
        with self._lock:
            con = self._connect()
            try:
                con.execute(
                    """
                    INSERT OR REPLACE INTO metrics_history
                    (ts, cpu_pct, steal_pct, mem_used_mb, mem_avail_mb, disk_pct,
                     load1, net_rx_bps, net_tx_bps, warp_ok, gemini_cc, svc_ok_count)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now,
                        float(row.get("cpu_pct", 0.0)),
                        float(row.get("steal_pct", 0.0)),
                        float(row.get("mem_used_mb", 0.0)),
                        float(row.get("mem_avail_mb", 0.0)),
                        float(row.get("disk_pct", 0.0)),
                        float(row.get("load1", 0.0)),
                        float(row.get("net_rx_bps", 0.0)),
                        float(row.get("net_tx_bps", 0.0)),
                        1 if row.get("warp_ok") else 0,
                        str(row.get("gemini_cc", ""))[:16],
                        int(row.get("svc_ok_count", 0)),
                    ),
                )
                con.execute("DELETE FROM metrics_history WHERE ts < ?", (cutoff,))
                con.commit()
            finally:
                con.close()

    def get_history(self, range_key: str = "24h") -> dict:
        now = int(time.time())
        hours = 168 if range_key == "7d" else 24
        since = now - hours * 3600
        with self._lock:
            con = self._connect()
            try:
                rows = [
                    dict(r)
                    for r in con.execute(
                        "SELECT * FROM metrics_history WHERE ts >= ? ORDER BY ts ASC",
                        (since,),
                    ).fetchall()
                ]
            finally:
                con.close()

        points = rows
        if len(rows) > 360:
            step = max(1, len(rows) // 360)
            points = rows[::step]
            if points[-1]["ts"] != rows[-1]["ts"]:
                points.append(rows[-1])

        total = len(rows)
        warp_ok_cnt = sum(1 for r in rows if r["warp_ok"] == 1)
        gemini_ok_cnt = sum(
            1
            for r in rows
            if r["warp_ok"] == 1
            and r["gemini_cc"]
            and r["gemini_cc"] not in {"CHN", "HKG", "MAC", "RUS", "ERR"}
        )
        return {
            "range": "7d" if hours == 168 else "24h",
            "sample_count": total,
            "warp_uptime_pct": round(warp_ok_cnt * 100.0 / total, 1) if total else None,
            "gemini_unlock_pct": round(gemini_ok_cnt * 100.0 / total, 1) if total else None,
            "points": points,
        }

    def get_geo_batch(self, ips: list[str]) -> dict[str, dict]:
        if not ips:
            return {}
        uniq = list(dict.fromkeys(ips))
        placeholders = ",".join("?" for _ in uniq)
        with self._lock:
            con = self._connect()
            try:
                rows = con.execute(
                    f"SELECT ip, country, region, city, isp, asn, updated_at FROM ip_geo_cache WHERE ip IN ({placeholders})",
                    uniq,
                ).fetchall()
                return {r["ip"]: dict(r) for r in rows}
            finally:
                con.close()

    def upsert_geo(self, geo: dict) -> None:
        with self._lock:
            con = self._connect()
            try:
                con.execute(
                    """
                    INSERT OR REPLACE INTO ip_geo_cache (ip, country, region, city, isp, asn, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        geo["ip"],
                        geo.get("country", "")[:64],
                        geo.get("region", "")[:64],
                        geo.get("city", "")[:64],
                        geo.get("isp", "")[:128],
                        geo.get("asn", "")[:128],
                        int(geo.get("updated_at") or time.time()),
                    ),
                )
                con.commit()
            finally:
                con.close()

    def record_user_ip_snapshot(self, snapshots: list[dict], now_ts: Optional[int] = None) -> int:
        now = int(now_ts or time.time())
        cutoff = now - 30 * 86400
        inserted = 0
        with self._lock:
            con = self._connect()
            try:
                for item in snapshots:
                    em = str(item["email"])
                    cur_up = int(item.get("up", 0))
                    cur_down = int(item.get("down", 0))
                    active_ips = [str(x).strip() for x in (item.get("active_ips") or []) if str(x).strip()]

                    prev = con.execute(
                        "SELECT last_up, last_down FROM user_traffic_state WHERE email = ?", (em,)
                    ).fetchone()
                    if prev is None:
                        delta_up = 0
                        delta_down = 0
                    else:
                        p_up, p_down = int(prev["last_up"]), int(prev["last_down"])
                        delta_up = (cur_up - p_up) if cur_up >= p_up else cur_up
                        delta_down = (cur_down - p_down) if cur_down >= p_down else cur_down

                    con.execute(
                        "INSERT OR REPLACE INTO user_traffic_state (email, last_up, last_down, updated_at) VALUES (?, ?, ?, ?)",
                        (em, cur_up, cur_down, now),
                    )

                    if active_ips:
                        n = len(active_ips)
                        share_up = delta_up // n
                        share_down = delta_down // n
                        rem_up = delta_up - share_up * n
                        rem_down = delta_down - share_down * n
                        for idx, ip in enumerate(active_ips):
                            du = share_up + (rem_up if idx == 0 else 0)
                            dd = share_down + (rem_down if idx == 0 else 0)
                            con.execute(
                                """
                                INSERT INTO user_ip_events (ts, email, ip, delta_up, delta_down, concurrent_ips)
                                VALUES (?, ?, ?, ?, ?, ?)
                                """,
                                (now, em, ip, du, dd, n),
                            )
                            inserted += 1
                    elif delta_up + delta_down > 0:
                        con.execute(
                            """
                            INSERT INTO user_ip_events (ts, email, ip, delta_up, delta_down, concurrent_ips)
                            VALUES (?, ?, 'unknown', ?, ?, 0)
                            """,
                            (now, em, delta_up, delta_down),
                        )
                        inserted += 1

                con.execute("DELETE FROM user_ip_events WHERE ts < ?", (cutoff,))
                con.commit()
            finally:
                con.close()
        return inserted

    def set_abuse_ack(self, email: str, mode: str, until_ts: int = 0) -> dict:
        em = str(email or "").strip()[:128]
        if not em:
            raise ValueError("email is required")
        if mode not in ("ack_24h", "exempt"):
            raise ValueError("invalid mode")
        now = int(time.time())
        until = int(until_ts) if mode == "ack_24h" else 0
        with self._lock:
            con = self._connect()
            try:
                con.execute(
                    """
                    INSERT OR REPLACE INTO abuse_acks (email, mode, until_ts, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (em, mode, until, now),
                )
                con.commit()
            finally:
                con.close()
        return {"email": em, "mode": mode, "until_ts": until, "updated_at": now}

    def clear_abuse_ack(self, email: str) -> None:
        em = str(email or "").strip()[:128]
        if not em:
            return
        with self._lock:
            con = self._connect()
            try:
                con.execute("DELETE FROM abuse_acks WHERE email = ?", (em,))
                con.commit()
            finally:
                con.close()

    def get_abuse_acks(self) -> dict[str, dict]:
        now = int(time.time())
        with self._lock:
            con = self._connect()
            try:
                con.execute("DELETE FROM abuse_acks WHERE mode = 'ack_24h' AND until_ts <= ?", (now,))
                rows = con.execute("SELECT email, mode, until_ts, updated_at FROM abuse_acks").fetchall()
                con.commit()
                return {
                    r["email"]: {
                        "mode": r["mode"],
                        "until_ts": int(r["until_ts"] or 0),
                        "updated_at": int(r["updated_at"] or 0),
                    }
                    for r in rows
                }
            finally:
                con.close()

    def get_user_ip_analytics(
        self,
        range_key: str = "24h",
        email_filter: str = "all",
        known_emails: Optional[list[str]] = None,
        exempt_emails: Optional[list[str]] = None,
    ) -> dict:
        now = int(time.time())
        cfg_map = {"1h": (1, 300), "24h": (24, 3600), "7d": (168, 6 * 3600), "30d": (720, 86400)}
        hours, bucket_sec = cfg_map.get(range_key, (24, 3600))
        since = now - hours * 3600
        since_24h = now - 24 * 3600

        with self._lock:
            con = self._connect()
            try:
                params = [since]
                where = "WHERE e.ts >= ?"
                if email_filter and email_filter != "all":
                    where += " AND e.email = ?"
                    params.append(email_filter)

                ip_rows = [
                    dict(r)
                    for r in con.execute(
                        f"""
                        SELECT
                            e.email, e.ip,
                            SUM(e.delta_up) AS up_bytes,
                            SUM(e.delta_down) AS down_bytes,
                            COUNT(*) AS hit_count,
                            MAX(e.concurrent_ips) AS max_concurrent,
                            MIN(e.ts) AS first_seen,
                            MAX(e.ts) AS last_seen,
                            COALESCE(g.country, '') AS country,
                            COALESCE(g.region, '') AS region,
                            COALESCE(g.city, '') AS city,
                            COALESCE(g.isp, '') AS isp,
                            COALESCE(g.asn, '') AS asn
                        FROM user_ip_events e
                        LEFT JOIN ip_geo_cache g ON e.ip = g.ip
                        {where}
                        GROUP BY e.email, e.ip
                        ORDER BY (SUM(e.delta_up) + SUM(e.delta_down)) DESC, MAX(e.ts) DESC
                        LIMIT 200
                        """,
                        params,
                    ).fetchall()
                ]

                bucket_raw = [
                    dict(r)
                    for r in con.execute(
                        f"""
                        SELECT
                            (e.ts / ?) * ? AS bucket_ts,
                            e.email,
                            SUM(e.delta_up) AS up_bytes,
                            SUM(e.delta_down) AS down_bytes,
                            COUNT(DISTINCT CASE WHEN e.ip != 'unknown' THEN e.ip END) AS unique_ips
                        FROM user_ip_events e
                        {where}
                        GROUP BY bucket_ts, e.email
                        ORDER BY bucket_ts ASC
                        """,
                        [bucket_sec, bucket_sec] + params,
                    ).fetchall()
                ]

                tracked_rows = con.execute(
                    "SELECT email, SUM(delta_up) AS up_b, SUM(delta_down) AS down_b, MIN(ts) AS first_ts FROM user_ip_events GROUP BY email"
                ).fetchall()
                tracked_by_email = {
                    r["email"]: {
                        "up_bytes": int(r["up_b"] or 0),
                        "down_bytes": int(r["down_b"] or 0),
                        "total_bytes": int(r["up_b"] or 0) + int(r["down_b"] or 0),
                        "since_ts": int(r["first_ts"] or 0),
                    }
                    for r in tracked_rows
                }
                tr_min = con.execute("SELECT MIN(ts) AS m FROM user_ip_events").fetchone()
                tracking_since = int(tr_min["m"] or 0) if tr_min else 0

                state_emails = [r["email"] for r in con.execute("SELECT email FROM user_traffic_state ORDER BY email").fetchall()]

                abuse_raw = [
                    dict(r)
                    for r in con.execute(
                        """
                        SELECT
                            e.email, e.ip, e.ts, e.delta_up, e.delta_down, e.concurrent_ips,
                            COALESCE(g.region, '') AS region,
                            COALESCE(g.city, '') AS city,
                            COALESCE(g.isp, '') AS isp
                        FROM user_ip_events e
                        LEFT JOIN ip_geo_cache g ON e.ip = g.ip
                        WHERE e.ts >= ?
                        """,
                        (since_24h,),
                    ).fetchall()
                ]
            finally:
                con.close()

        start_b = (since // bucket_sec) * bucket_sec
        end_b = (now // bucket_sec) * bucket_sec
        bmap: dict[int, dict] = {}
        t_cur = start_b
        while t_cur <= end_b:
            bmap[t_cur] = {"bucket_ts": t_cur, "up_bytes": 0, "down_bytes": 0, "unique_ips": 0, "by_email": {}}
            t_cur += bucket_sec

        for r in bucket_raw:
            bts = int(r["bucket_ts"])
            if bts not in bmap:
                bmap[bts] = {"bucket_ts": bts, "up_bytes": 0, "down_bytes": 0, "unique_ips": 0, "by_email": {}}
            b = bmap[bts]
            u = int(r["up_bytes"] or 0)
            d = int(r["down_bytes"] or 0)
            b["up_bytes"] += u
            b["down_bytes"] += d
            b["unique_ips"] += int(r["unique_ips"] or 0)
            em = r["email"]
            b["by_email"][em] = b["by_email"].get(em, 0) + u + d

        bucket_rows = [bmap[k] for k in sorted(bmap.keys())]

        per_user: dict[str, dict] = {}
        for r in abuse_raw:
            em = r["email"]
            u = per_user.setdefault(
                em,
                {
                    "email": em,
                    "ips_24h": set(),
                    "regions_24h": set(),
                    "cities_24h": set(),
                    "isps_24h": set(),
                    "bytes_24h": 0,
                    "max_concurrent_ips": 0,
                    "hourly_bytes": {},
                },
            )
            if r["ip"] and r["ip"] != "unknown":
                u["ips_24h"].add(r["ip"])
            if r["region"]:
                u["regions_24h"].add(r["region"])
            if r["city"]:
                u["cities_24h"].add(r["city"])
            if r["isp"]:
                u["isps_24h"].add(r["isp"])
            tot = int(r["delta_up"] or 0) + int(r["delta_down"] or 0)
            u["bytes_24h"] += tot
            if int(r["concurrent_ips"] or 0) > u["max_concurrent_ips"]:
                u["max_concurrent_ips"] = int(r["concurrent_ips"] or 0)
            hb = int(r["ts"]) // 3600
            u["hourly_bytes"][hb] = u["hourly_bytes"].get(hb, 0) + tot

        ordered_emails = list(dict.fromkeys((known_emails or []) + state_emails + list(per_user.keys())))
        cfg_exempt = {str(x).strip() for x in (exempt_emails or []) if str(x).strip()}
        db_acks = self.get_abuse_acks()
        abuse_summary = []
        for em in ordered_emails:
            ack_mode = ""
            ack_until = 0
            suppressed = False
            if em in cfg_exempt:
                ack_mode = "config_exempt"
                suppressed = True
            elif em in db_acks:
                row_ack = db_acks[em]
                if row_ack["mode"] == "exempt":
                    ack_mode = "exempt"
                    suppressed = True
                elif row_ack["mode"] == "ack_24h" and row_ack["until_ts"] > now:
                    ack_mode = "ack_24h"
                    ack_until = row_ack["until_ts"]
                    suppressed = True

            u = per_user.get(em)
            if not u:
                abuse_summary.append(
                    {
                        "email": em,
                        "unique_ips_24h": 0,
                        "unique_regions_24h": 0,
                        "unique_cities_24h": 0,
                        "unique_isps_24h": 0,
                        "bytes_24h": 0,
                        "peak_hour_bytes": 0,
                        "max_concurrent_ips": 0,
                        "risk_level": "ok",
                        "raw_risk_level": "ok",
                        "reasons": [],
                        "suppressed": suppressed,
                        "ack_mode": ack_mode,
                        "ack_until": ack_until,
                    }
                )
                continue
            ip_cnt = len(u["ips_24h"])
            reg_cnt = len(u["regions_24h"])
            city_cnt = len(u["cities_24h"])
            isp_cnt = len(u["isps_24h"])
            peak_h = max(u["hourly_bytes"].values()) if u["hourly_bytes"] else 0
            reasons = []
            level = "ok"

            if ip_cnt >= 10:
                level = "high"
                reasons.append(f"24h 出现 {ip_cnt} 个不同 IP（疑似外泄或多人共享）")
            elif ip_cnt >= 6:
                level = "warn"
                reasons.append(f"24h 出现 {ip_cnt} 个不同 IP")

            if reg_cnt >= 2:
                if u["max_concurrent_ips"] >= 2:
                    level = "high"
                    reasons.append(f"跨 {reg_cnt} 个地区且存在并发多 IP")
                else:
                    if level == "ok":
                        level = "warn"
                    reasons.append(f"24h 跨 {reg_cnt} 个地区（{', '.join(sorted(u['regions_24h'])[:3])}）")
            elif city_cnt >= 3:
                if level == "ok":
                    level = "warn"
                reasons.append(f"24h 跨 {city_cnt} 个城市")

            if u["bytes_24h"] >= 15 * 1024 ** 3:
                if level == "ok":
                    level = "warn"
                reasons.append(f"24h 流量 {round(u['bytes_24h'] / (1024 ** 3), 2)} GB")
            if peak_h >= 5 * 1024 ** 3:
                if level == "ok":
                    level = "warn"
                reasons.append(f"单小时峰值 {round(peak_h / (1024 ** 3), 2)} GB")

            effective_level = "ok" if suppressed else level
            abuse_summary.append(
                {
                    "email": em,
                    "unique_ips_24h": ip_cnt,
                    "unique_regions_24h": reg_cnt,
                    "unique_cities_24h": city_cnt,
                    "unique_isps_24h": isp_cnt,
                    "bytes_24h": u["bytes_24h"],
                    "peak_hour_bytes": peak_h,
                    "max_concurrent_ips": u["max_concurrent_ips"],
                    "risk_level": effective_level,
                    "raw_risk_level": level,
                    "reasons": reasons,
                    "suppressed": suppressed,
                    "ack_mode": ack_mode,
                    "ack_until": ack_until,
                }
            )

        for r in ip_rows:
            r["total_bytes"] = int(r["up_bytes"] or 0) + int(r["down_bytes"] or 0)
            loc_parts = [p for p in [r.get("country"), r.get("region"), r.get("city")] if p]
            r["location"] = " · ".join(dict.fromkeys(loc_parts)) if loc_parts else ("未归属" if r["ip"] == "unknown" else "解析中")

        return {
            "ok": True,
            "range": range_key,
            "email": email_filter,
            "bucket_sec": bucket_sec,
            "tracking_since": tracking_since,
            "tracked_by_email": tracked_by_email,
            "ip_records": ip_rows,
            "buckets": bucket_rows,
            "abuse_summary": abuse_summary,
        }

    def add_audit(self, ip: str, action: str, target: str = "", ok: bool = True, detail: str = "") -> None:
        now = int(time.time())
        with self._lock:
            con = self._connect()
            try:
                con.execute(
                    "INSERT INTO audit_logs (ts, ip, action, target, ok, detail) VALUES (?, ?, ?, ?, ?, ?)",
                    (now, str(ip)[:64], str(action)[:64], str(target)[:128], 1 if ok else 0, str(detail)[:500]),
                )
                con.execute(
                    "DELETE FROM audit_logs WHERE id NOT IN (SELECT id FROM audit_logs ORDER BY id DESC LIMIT 2000)"
                )
                con.commit()
            finally:
                con.close()

    def get_audit(self, limit: int = 50) -> list[dict]:
        lim = max(1, min(200, int(limit)))
        with self._lock:
            con = self._connect()
            try:
                rows = con.execute(
                    "SELECT id, ts, ip, action, target, ok, detail FROM audit_logs ORDER BY id DESC LIMIT ?",
                    (lim,),
                ).fetchall()
                return [
                    {
                        "id": r["id"],
                        "ts": r["ts"],
                        "ip": r["ip"],
                        "action": r["action"],
                        "target": r["target"],
                        "ok": bool(r["ok"]),
                        "detail": r["detail"],
                    }
                    for r in rows
                ]
            finally:
                con.close()
