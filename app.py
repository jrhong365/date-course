"""
Date Navigation (데이트 내비게이션) - Local Full-Stack Development Server
Zero external dependencies (Python 3 standard library).

Run locally:
    python3 app.py
Then open:
    http://127.0.0.1:8080

For production deployment on Vercel:
    - Static frontend is served from public/
    - Serverless backend API runs via api/index.py + vercel.json
    - Cloud database runs via Supabase PostgreSQL (SUPABASE_URL + SUPABASE_ANON_KEY)
"""

import json
import mimetypes
import os
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from backend_router import handle_api_request
from db_store import DateNavStore, get_catalog

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PUBLIC_DIR = os.path.join(BASE_DIR, "public")
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8080"))


class LocalDateNavHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        print(f"[HTTP] {self.address_string()} - {format % args}")

    def _send_json(self, status: int, data: dict) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        full_path = os.path.normpath(os.path.join(PUBLIC_DIR, clean))
        if not full_path.startswith(PUBLIC_DIR) or not os.path.isfile(full_path):
            full_path = os.path.join(PUBLIC_DIR, "index.html")
        ctype, _ = mimetypes.guess_type(full_path)
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(full_path, "rb") as f:
            content = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if not parsed.path.startswith("/api/"):
            self._serve_static(parsed.path)
            return
        status, payload = handle_api_request("GET", parsed.path, {})
        self._send_json(status, payload)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        status, payload = handle_api_request("POST", parsed.path, self._read_json_body())
        self._send_json(status, payload)

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        status, payload = handle_api_request("DELETE", parsed.path, {})
        self._send_json(status, payload)


def main():
    cat = get_catalog()
    store = DateNavStore()
    db_info = store.get_db_status()
    store.close()
    server = ThreadingHTTPServer((HOST, PORT), LocalDateNavHandler)
    print("======================================================")
    print("  데이트 내비게이션 (Date Navigation) 서버 실행 중!")
    print(f"  접속 주소: http://127.0.0.1:{PORT}")
    print(f"  장소 DB  : 검증 {cat.verified_count}건 + 정제 공공데이터 {cat.clean_public_count:,}건")
    print(f"  클라우드DB: {db_info['provider']} ({db_info['mode']})")
    print("======================================================")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n서버를 종료합니다.")
        server.server_close()


if __name__ == "__main__":
    main()
