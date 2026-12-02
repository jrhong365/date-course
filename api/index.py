"""
Vercel Python Serverless Function entrypoint for Date Navigation (/api/*).
All /api/* routes are rewritten here via vercel.json.
"""

import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from backend_router import handle_api_request  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, data: dict) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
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

    def _resolve_route_path(self) -> str:
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if "__path" in qs and qs["__path"]:
            route_path = qs["__path"][0]
        elif parsed.path in ("/api/index.py", "/api/index", "/"):
            route_path = (
                self.headers.get("x-vercel-original-path")
                or self.headers.get("x-invoke-path")
                or parsed.path
            )
        else:
            route_path = parsed.path
        route_path = urllib.parse.urlparse(route_path).path
        if not route_path.startswith("/"):
            route_path = "/" + route_path
        return route_path

    def _dispatch(self, method: str) -> None:
        route_path = self._resolve_route_path()
        body = self._read_json_body() if method in ("POST", "PUT", "PATCH") else {}
        status, payload = handle_api_request(method, route_path, body)
        self._send_json(status, payload)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")
