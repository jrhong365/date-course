"""
Unified Data & Database Store for Date Navigation (데이트 내비게이션).

1. PlaceCatalog:
   - Loads verified real places (data/verified_places.json) + sanitized nationwide
     public places (data/public_places_clean.json.gz) into fast in-memory indexes.
   - Zero heavy SQLite binary needed -> instant cold start on Vercel Serverless.

2. DateNavStore:
   - Primary backend: Supabase PostgreSQL via PostgREST REST API (zero external packages).
     Activated automatically when SUPABASE_URL + SUPABASE_ANON_KEY (or SUPABASE_KEY)
     environment variables are set.
   - Local fallback: Lightweight SQLite runtime DB (/tmp/date_nav_runtime.db on Vercel,
     data/runtime.db locally) when Supabase env vars are not yet configured.
"""

import collections
import datetime
import gzip
import json
import os
import sqlite3
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VERIFIED_PATH = os.path.join(BASE_DIR, "data", "verified_places.json")
CLEAN_GZ_PATH = os.path.join(BASE_DIR, "data", "public_places_clean.json.gz")

IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))
FALLBACK_DB_PATH = (
    "/tmp/date_nav_runtime.db"
    if IS_VERCEL
    else os.path.join(BASE_DIR, "data", "runtime.db")
)

# Process-level in-memory TTL cache for external API responses
_API_CACHE: dict[str, tuple[float, object]] = {}
_CATALOG_SINGLETON = None


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def _load_dotenv_if_present() -> None:
    """Load local .env file if present (never overrides existing process env vars)."""
    env_path = os.path.join(BASE_DIR, ".env")
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        pass


_load_dotenv_if_present()


class PlaceCatalog:
    """Fast read-only in-memory catalog of verified + sanitized Korean public data places."""

    def __init__(self) -> None:
        self.places: list[dict] = []
        self.by_sido: dict[str, list[dict]] = collections.defaultdict(list)
        self.by_region: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
        self.verified_count: int = 0
        self.clean_public_count: int = 0
        self._load()

    def _load(self) -> None:
        loaded: list[dict] = []
        if os.path.isfile(VERIFIED_PATH):
            with open(VERIFIED_PATH, "r", encoding="utf-8") as f:
                vp = json.load(f)
                self.verified_count = len(vp)
                loaded.extend(vp)

        if os.path.isfile(CLEAN_GZ_PATH):
            with gzip.open(CLEAN_GZ_PATH, "rt", encoding="utf-8") as gz:
                cp = json.load(gz)
                self.clean_public_count = len(cp)
                loaded.extend(cp)

        # Sort once by date_score descending so verified places naturally lead
        loaded.sort(key=lambda p: (-int(p.get("date_score", 50)), p.get("name", "")))
        self.places = loaded
        for p in loaded:
            sido = p.get("sido", "")
            sig = p.get("sigungu", "")
            if sido:
                self.by_sido[sido].append(p)
                if sig:
                    self.by_region[(sido, sig)].append(p)

    def query(self, sido: str, sigungu: str = "") -> list[dict]:
        if sigungu:
            return self.by_region.get((sido, sigungu), [])
        return self.by_sido.get(sido, [])

    def get_summary(self) -> dict:
        cat_counter = collections.Counter(p.get("category", "기타") for p in self.places)
        categories = [{"category": k, "count": v} for k, v in cat_counter.most_common()]

        sido_totals = collections.Counter()
        sig_counts: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        for p in self.places:
            s = p.get("sido", "")
            g = p.get("sigungu", "")
            if not s or s == "전국":
                continue
            sido_totals[s] += 1
            if g:
                sig_counts[s][g] += 1

        preferred_order = [
            "서울", "경기", "인천", "부산", "제주", "강원", "대구", "대전",
            "경북", "경남", "전북", "충남", "충북", "울산", "세종", "광주", "전남",
        ]
        sidos_sorted = sorted(
            sig_counts.keys(),
            key=lambda s: (preferred_order.index(s) if s in preferred_order else 99, -sido_totals[s]),
        )
        regions = []
        for s in sidos_sorted:
            # Sort sigungus putting verified-heavy districts first, then by count
            verified_sigs = {
                p["sigungu"]
                for p in self.by_sido.get(s, [])
                if p.get("source") == "verified_public"
            }
            sigs_sorted = sorted(
                sig_counts[s].items(),
                key=lambda kv: (kv[0] not in verified_sigs, -kv[1], kv[0]),
            )
            regions.append({
                "sido": s,
                "total": sido_totals[s],
                "sigungus": [{"name": name, "count": cnt} for name, cnt in sigs_sorted],
            })

        return {
            "total_places": len(self.places),
            "verified_places": self.verified_count,
            "clean_public_places": self.clean_public_count,
            "categories": categories,
            "regions": regions,
        }


def get_catalog() -> PlaceCatalog:
    global _CATALOG_SINGLETON
    if _CATALOG_SINGLETON is None:
        _CATALOG_SINGLETON = PlaceCatalog()
    return _CATALOG_SINGLETON


class DateNavStore:
    """
    Persistence layer supporting Supabase PostgreSQL (REST API) with
    automatic local SQLite fallback when Supabase credentials are absent.
    """

    def __init__(self) -> None:
        self.supabase_url = (
            os.environ.get("SUPABASE_URL")
            or os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
            or ""
        ).rstrip("/")
        self.supabase_key = (
            os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
            or os.environ.get("SUPABASE_ANON_KEY")
            or os.environ.get("SUPABASE_KEY")
            or os.environ.get("NEXT_PUBLIC_SUPABASE_ANON_KEY")
            or ""
        ).strip()
        self.use_supabase = bool(self.supabase_url and self.supabase_key)
        self._sqlite_conn: sqlite3.Connection | None = None
        if not self.use_supabase:
            self._init_sqlite()

    # -------------------- SQLite Fallback --------------------
    def _init_sqlite(self) -> sqlite3.Connection:
        if self._sqlite_conn is not None:
            return self._sqlite_conn
        os.makedirs(os.path.dirname(FALLBACK_DB_PATH), exist_ok=True)
        conn = sqlite3.connect(FALLBACK_DB_PATH, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS saved_courses (
                course_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                sido TEXT NOT NULL,
                sigungu TEXT DEFAULT '',
                time_slot TEXT DEFAULT '종일',
                concept TEXT DEFAULT '힐링',
                companion TEXT DEFAULT '커플',
                course_json TEXT NOT NULL,
                is_saved INTEGER DEFAULT 0,
                share_count INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                course_id TEXT DEFAULT '',
                rating INTEGER NOT NULL,
                tags TEXT DEFAULT '',
                comment TEXT DEFAULT '',
                sido TEXT DEFAULT '',
                sigungu TEXT DEFAULT '',
                concept TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS metrics_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                meta TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS api_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT NOT NULL,
                endpoint TEXT NOT NULL,
                status TEXT NOT NULL,
                item_count INTEGER DEFAULT 0,
                elapsed_ms INTEGER DEFAULT 0,
                message TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT DEFAULT ''
            );
            """
        )
        conn.commit()
        self._sqlite_conn = conn
        return conn

    def close(self) -> None:
        if self._sqlite_conn is not None:
            try:
                self._sqlite_conn.close()
            except Exception:
                pass
            self._sqlite_conn = None

    # -------------------- Supabase PostgREST Helper --------------------
    def _sb_request(
        self,
        method: str,
        table: str,
        query: str = "",
        payload=None,
        prefer: str = "return=representation",
        timeout: float = 4.0,
    ):
        url = f"{self.supabase_url}/rest/v1/{table}"
        if query:
            url = f"{url}?{query}"
        headers = {
            "apikey": self.supabase_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        # Only pass Authorization: Bearer for legacy JWT keys (eyJ...);
        # new Supabase sb_publishable_ / sb_secret_ keys authenticate via apikey header alone.
        if self.supabase_key.startswith("eyJ"):
            headers["Authorization"] = f"Bearer {self.supabase_key}"
        if prefer:
            headers["Prefer"] = prefer
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        ctx = ssl.create_default_context()
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="replace").strip()
            return json.loads(raw) if raw else []

    def get_db_status(self) -> dict:
        if self.use_supabase:
            try:
                self._sb_request("GET", "saved_courses", "select=course_id&limit=1", prefer="", timeout=3.0)
                return {
                    "provider": "Supabase PostgreSQL",
                    "connected": True,
                    "mode": "cloud",
                    "host": urllib.parse.urlparse(self.supabase_url).netloc,
                    "message": "Supabase 클라우드 DB 실시간 연결됨",
                }
            except Exception as exc:
                return {
                    "provider": "Supabase PostgreSQL",
                    "connected": False,
                    "mode": "cloud_error",
                    "host": urllib.parse.urlparse(self.supabase_url).netloc,
                    "message": f"Supabase 연결 확인 필요: {str(exc)[:100]}",
                }
        return {
            "provider": "SQLite 로컬 폴백",
            "connected": True,
            "mode": "local_fallback",
            "host": "local",
            "message": "SUPABASE_URL 환경변수를 설정하면 즉시 Supabase PostgreSQL로 전환됩니다.",
        }

    # -------------------- In-Memory API Cache --------------------
    def get_cache(self, key: str, ttl_seconds: int = 1800):
        entry = _API_CACHE.get(key)
        if not entry:
            return None
        ts, val = entry
        if time.time() - ts > ttl_seconds:
            _API_CACHE.pop(key, None)
            return None
        return val

    def set_cache(self, key: str, val) -> None:
        _API_CACHE[key] = (time.time(), val)

    def clear_cache(self) -> None:
        _API_CACHE.clear()

    # -------------------- Settings --------------------
    def get_setting(self, key: str, default: str = "") -> str:
        env_val = os.environ.get(key, "").strip()
        if self.use_supabase:
            try:
                rows = self._sb_request(
                    "GET",
                    "app_settings",
                    f"select=value&key=eq.{urllib.parse.quote(key)}&limit=1",
                    prefer="",
                )
                if rows and rows[0].get("value"):
                    return str(rows[0]["value"])
            except Exception:
                pass
            return env_val or default

        conn = self._init_sqlite()
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        if row and row[0]:
            return str(row[0])
        return env_val or default

    def set_setting(self, key: str, value: str) -> None:
        val = value.strip()
        if self.use_supabase:
            try:
                self._sb_request(
                    "POST",
                    "app_settings",
                    "on_conflict=key",
                    payload={"key": key, "value": val},
                    prefer="resolution=merge-duplicates,return=minimal",
                )
                return
            except Exception:
                pass
        conn = self._init_sqlite()
        conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)", (key, val))
        conn.commit()

    # -------------------- Courses --------------------
    def upsert_course(self, course: dict, is_saved: bool = False) -> None:
        now = course.get("created_at") or _now_iso()
        if self.use_supabase:
            try:
                self._sb_request(
                    "POST",
                    "saved_courses",
                    "on_conflict=course_id",
                    payload={
                        "course_id": course["course_id"],
                        "title": course["title"],
                        "sido": course["sido"],
                        "sigungu": course.get("sigungu", ""),
                        "time_slot": course.get("time_slot", "종일"),
                        "concept": course.get("concept", "힐링"),
                        "companion": course.get("companion", "커플"),
                        "course_json": course,
                        "is_saved": bool(is_saved),
                        "share_count": int(course.get("share_count", 0)),
                    },
                    prefer="resolution=merge-duplicates,return=minimal",
                )
                return
            except Exception:
                pass

        conn = self._init_sqlite()
        conn.execute(
            """INSERT OR REPLACE INTO saved_courses
               (course_id, title, sido, sigungu, time_slot, concept, companion,
                course_json, is_saved, share_count, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                course["course_id"],
                course["title"],
                course["sido"],
                course.get("sigungu", ""),
                course.get("time_slot", "종일"),
                course.get("concept", "힐링"),
                course.get("companion", "커플"),
                json.dumps(course, ensure_ascii=False),
                1 if is_saved else 0,
                int(course.get("share_count", 0)),
                now,
            ),
        )
        conn.commit()

    def get_course(self, course_id: str) -> dict | None:
        if self.use_supabase:
            try:
                rows = self._sb_request(
                    "GET",
                    "saved_courses",
                    f"select=course_json,is_saved,share_count&course_id=eq.{urllib.parse.quote(course_id)}&limit=1",
                    prefer="",
                )
                if not rows:
                    return None
                r = rows[0]
                c = r["course_json"] if isinstance(r["course_json"], dict) else json.loads(r["course_json"])
                c["is_saved"] = bool(r.get("is_saved"))
                c["share_count"] = int(r.get("share_count") or 0)
                return c
            except Exception:
                return None

        conn = self._init_sqlite()
        row = conn.execute(
            "SELECT course_json, is_saved, share_count FROM saved_courses WHERE course_id = ?",
            (course_id,),
        ).fetchone()
        if not row:
            return None
        c = json.loads(row["course_json"])
        c["is_saved"] = bool(row["is_saved"])
        c["share_count"] = int(row["share_count"] or 0)
        return c

    def update_course_json(self, course_id: str, course: dict) -> None:
        if self.use_supabase:
            try:
                self._sb_request(
                    "PATCH",
                    "saved_courses",
                    f"course_id=eq.{urllib.parse.quote(course_id)}",
                    payload={"course_json": course},
                    prefer="return=minimal",
                )
                return
            except Exception:
                pass
        conn = self._init_sqlite()
        conn.execute(
            "UPDATE saved_courses SET course_json = ? WHERE course_id = ?",
            (json.dumps(course, ensure_ascii=False), course_id),
        )
        conn.commit()

    def set_course_saved(self, course_id: str, save_flag: bool) -> bool:
        course = self.get_course(course_id)
        if not course:
            return False
        course["is_saved"] = bool(save_flag)
        if self.use_supabase:
            try:
                self._sb_request(
                    "PATCH",
                    "saved_courses",
                    f"course_id=eq.{urllib.parse.quote(course_id)}",
                    payload={"is_saved": bool(save_flag), "course_json": course},
                    prefer="return=minimal",
                )
                if save_flag:
                    self.log_metric("course_saved", course_id)
                return True
            except Exception:
                return False

        conn = self._init_sqlite()
        conn.execute(
            "UPDATE saved_courses SET is_saved = ?, course_json = ? WHERE course_id = ?",
            (1 if save_flag else 0, json.dumps(course, ensure_ascii=False), course_id),
        )
        conn.commit()
        if save_flag:
            self.log_metric("course_saved", course_id)
        return True

    def increment_share(self, course_id: str) -> None:
        course = self.get_course(course_id)
        new_cnt = int(course.get("share_count", 0)) + 1 if course else 1
        if self.use_supabase:
            try:
                self._sb_request(
                    "PATCH",
                    "saved_courses",
                    f"course_id=eq.{urllib.parse.quote(course_id)}",
                    payload={"share_count": new_cnt},
                    prefer="return=minimal",
                )
            except Exception:
                pass
        else:
            conn = self._init_sqlite()
            conn.execute(
                "UPDATE saved_courses SET share_count = share_count + 1 WHERE course_id = ?",
                (course_id,),
            )
            conn.commit()
        self.log_metric("course_shared", course_id)

    def list_saved_courses(self, limit: int = 50) -> list[dict]:
        rows = []
        if self.use_supabase:
            try:
                rows = self._sb_request(
                    "GET",
                    "saved_courses",
                    f"select=course_id,title,sido,sigungu,time_slot,concept,companion,course_json,share_count,created_at"
                    f"&is_saved=eq.true&order=created_at.desc&limit={limit}",
                    prefer="",
                )
            except Exception:
                rows = []
        else:
            conn = self._init_sqlite()
            db_rows = conn.execute(
                """SELECT course_id, title, sido, sigungu, time_slot, concept, companion,
                          course_json, share_count, created_at
                   FROM saved_courses
                   WHERE is_saved = 1
                   ORDER BY created_at DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()
            rows = [dict(r) for r in db_rows]

        items = []
        for r in rows:
            c = r["course_json"] if isinstance(r["course_json"], dict) else json.loads(r["course_json"])
            items.append({
                "course_id": r["course_id"],
                "title": r["title"],
                "region_display": c.get("region_display", f"{r['sido']} {r['sigungu']}").strip(),
                "time_slot": r["time_slot"],
                "concept": r["concept"],
                "companion": r["companion"],
                "stop_count": len(c.get("stops", [])),
                "stop_names": [s["name"] for s in c.get("stops", [])],
                "total_distance_km": c.get("route_summary", {}).get("total_distance_km", 0),
                "share_count": int(r.get("share_count") or 0),
                "created_at": str(r.get("created_at") or "")[:19].replace("T", " "),
            })
        return items

    # -------------------- Feedback --------------------
    def add_feedback(
        self,
        course_id: str,
        rating: int,
        tags_str: str,
        comment: str,
        sido: str,
        sigungu: str,
        concept: str,
    ) -> None:
        now = _now_iso()
        if self.use_supabase:
            try:
                self._sb_request(
                    "POST",
                    "feedback",
                    payload={
                        "course_id": course_id,
                        "rating": rating,
                        "tags": tags_str,
                        "comment": comment,
                        "sido": sido,
                        "sigungu": sigungu,
                        "concept": concept,
                    },
                    prefer="return=minimal",
                )
                return
            except Exception:
                pass
        conn = self._init_sqlite()
        conn.execute(
            """INSERT INTO feedback (course_id, rating, tags, comment, sido, sigungu, concept, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (course_id, rating, tags_str, comment, sido, sigungu, concept, now),
        )
        conn.commit()

    # -------------------- Metrics & API Logs --------------------
    def log_metric(self, event_type: str, meta: str = "") -> None:
        now = _now_iso()
        if self.use_supabase:
            try:
                self._sb_request(
                    "POST",
                    "metrics_events",
                    payload={"event_type": event_type, "meta": meta[:240]},
                    prefer="return=minimal",
                )
                return
            except Exception:
                pass
        conn = self._init_sqlite()
        conn.execute(
            "INSERT INTO metrics_events (event_type, meta, created_at) VALUES (?, ?, ?)",
            (event_type, meta[:240], now),
        )
        conn.commit()

    def log_api(
        self,
        provider: str,
        endpoint: str,
        status: str,
        item_count: int,
        elapsed_ms: int,
        message: str = "",
    ) -> None:
        now = _now_iso()
        if self.use_supabase:
            try:
                self._sb_request(
                    "POST",
                    "api_logs",
                    payload={
                        "provider": provider,
                        "endpoint": endpoint,
                        "status": status,
                        "item_count": item_count,
                        "elapsed_ms": elapsed_ms,
                        "message": message[:240],
                    },
                    prefer="return=minimal",
                )
                return
            except Exception:
                pass
        try:
            conn = self._init_sqlite()
            conn.execute(
                """INSERT INTO api_logs
                   (provider, endpoint, status, item_count, elapsed_ms, message, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (provider, endpoint, status, item_count, elapsed_ms, message[:240], now),
            )
            conn.commit()
        except Exception:
            pass

    def get_recent_api_logs(self, limit: int = 15) -> list[dict]:
        if self.use_supabase:
            try:
                rows = self._sb_request(
                    "GET",
                    "api_logs",
                    f"select=provider,endpoint,status,item_count,elapsed_ms,message,created_at"
                    f"&order=id.desc&limit={limit}",
                    prefer="",
                )
                for r in rows:
                    r["created_at"] = str(r.get("created_at") or "")[:19].replace("T", " ")
                return rows
            except Exception:
                return []

        conn = self._init_sqlite()
        rows = conn.execute(
            """SELECT provider, endpoint, status, item_count, elapsed_ms, message, created_at
               FROM api_logs ORDER BY id DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_metrics(self) -> dict:
        if self.use_supabase:
            try:
                ev_rows = self._sb_request("GET", "metrics_events", "select=event_type&limit=2000", prefer="")
                gen_cnt = sum(1 for r in ev_rows if r.get("event_type") == "course_generated")
                swap_cnt = sum(1 for r in ev_rows if r.get("event_type") == "place_swapped")

                course_rows = self._sb_request("GET", "saved_courses", "select=is_saved,share_count&limit=2000", prefer="")
                saved_cnt = sum(1 for r in course_rows if r.get("is_saved"))
                share_cnt = sum(int(r.get("share_count") or 0) for r in course_rows)

                api_rows = self._sb_request("GET", "api_logs", "select=status&status=eq.OK&limit=2000", prefer="")
                api_ok_cnt = len(api_rows)

                fb_rows = self._sb_request(
                    "GET",
                    "feedback",
                    "select=rating,tags,comment,sido,sigungu,concept,created_at&order=id.desc&limit=500",
                    prefer="",
                )
            except Exception:
                gen_cnt = saved_cnt = share_cnt = swap_cnt = api_ok_cnt = 0
                fb_rows = []
        else:
            conn = self._init_sqlite()
            gen_cnt = conn.execute(
                "SELECT COUNT(*) FROM metrics_events WHERE event_type = 'course_generated'"
            ).fetchone()[0]
            saved_cnt = conn.execute(
                "SELECT COUNT(*) FROM saved_courses WHERE is_saved = 1"
            ).fetchone()[0]
            share_cnt = conn.execute(
                "SELECT COALESCE(SUM(share_count), 0) FROM saved_courses"
            ).fetchone()[0]
            swap_cnt = conn.execute(
                "SELECT COUNT(*) FROM metrics_events WHERE event_type = 'place_swapped'"
            ).fetchone()[0]
            api_ok_cnt = conn.execute(
                "SELECT COUNT(*) FROM api_logs WHERE status = 'OK'"
            ).fetchone()[0]
            fb_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT rating, tags, comment, sido, sigungu, concept, created_at FROM feedback ORDER BY id DESC"
                ).fetchall()
            ]

        fb_count = len(fb_rows)
        avg_rating = round(sum(int(r["rating"]) for r in fb_rows) / fb_count, 2) if fb_count else 0.0
        tag_counter = collections.Counter()
        recent_reviews = []
        for idx, r in enumerate(fb_rows):
            if r.get("tags"):
                for t in str(r["tags"]).split(","):
                    t = t.strip()
                    if t:
                        tag_counter[t] += 1
            if idx < 8:
                recent_reviews.append({
                    "rating": int(r["rating"]),
                    "tags": [t.strip() for t in str(r.get("tags") or "").split(",") if t.strip()],
                    "comment": r.get("comment") or "",
                    "region": f"{r.get('sido') or ''} {r.get('sigungu') or ''}".strip(),
                    "concept": r.get("concept") or "",
                    "created_at": str(r.get("created_at") or "")[:19].replace("T", " "),
                })

        return {
            "courses_generated": gen_cnt,
            "courses_saved": saved_cnt,
            "courses_shared": share_cnt,
            "places_swapped": swap_cnt,
            "public_api_calls_ok": api_ok_cnt,
            "feedback_count": fb_count,
            "avg_rating": avg_rating,
            "top_tags": [{"tag": k, "count": v} for k, v in tag_counter.most_common(6)],
            "recent_reviews": recent_reviews,
        }
