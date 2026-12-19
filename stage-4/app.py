"""Tablekeeper Stage 4 HTTP server.

Pure standard library: ThreadingHTTPServer + JSON, plus a small static file
handler that serves the browser UI and its assets from inside the image.
Routing, JSON parsing and the error envelope live here; domain rules live in
service.py.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import sys
import traceback
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from service import ApiError, Service

SERVICE = Service()

POLICIES_RE = re.compile(r"^/restaurants/([^/]+)/policies$")
REPLANS_RE = re.compile(r"^/restaurants/([^/]+)/replans$")
APPLY_RE = re.compile(r"^/restaurants/([^/]+)/replans/([^/]+)/apply$")
AMEND_RE = re.compile(r"^/series/([^/]+)/amend$")
SERIES_RE = re.compile(r"^/series/([^/]+)$")

STATIC_DIR = pathlib.Path(__file__).resolve().parent / "static"

SCREEN_ROUTES = {
    "/": "index.html",
    "/signup": "index.html",
    "/login": "index.html",
    "/lookup": "index.html",
}

STATIC_TYPES = {
    "app.css": "text/css; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
}


def _load_assets():
    assets = {}
    for name in ("index.html", "app.css", "app.js"):
        try:
            assets[name] = (STATIC_DIR / name).read_bytes()
        except OSError:
            assets[name] = b""
    return assets


ASSETS = _load_assets()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    # ---- response plumbing -------------------------------------------------
    def _send(self, status, payload=None):
        if payload is None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_asset(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _fail(self, status, code, message=None):
        self._send(status, {"error": {"code": code, "message": message or code}})

    # ---- request plumbing --------------------------------------------------
    def _read_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if length < 0:
            length = 0
        if length > 50 * 1024 * 1024:
            length = 50 * 1024 * 1024
        return self.rfile.read(length) if length else b""

    def _json_object(self):
        raw = self._raw
        if not raw:
            raise ApiError(400, "malformed_request")
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "malformed_request")
        if not isinstance(parsed, dict):
            raise ApiError(400, "malformed_request")
        return parsed

    def _auth_user(self):
        header = self.headers.get("Authorization")
        if not header:
            raise ApiError(401, "unauthenticated")
        parts = header.split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            raise ApiError(401, "unauthenticated")
        token = parts[1].strip()
        if not token:
            raise ApiError(401, "unauthenticated")
        user_id = SERVICE.resolve_token(token)
        if user_id is None:
            raise ApiError(401, "unauthenticated")
        return user_id

    def _optional_user(self):
        """Caller id, or None when unauthenticated (owner-only 404 routes)."""
        try:
            return self._auth_user()
        except ApiError:
            return None

    def _idempotency_key(self):
        key = self.headers.get("Idempotency-Key")
        if key is None or key == "":
            raise ApiError(400, "missing_idempotency_key")
        if len(key) > 255:
            raise ApiError(422, "validation_failed")
        return key

    # ---- HTTP methods ------------------------------------------------------
    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("HEAD")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def _dispatch(self, method):
        self._raw = self._read_body()
        try:
            self._route(method)
        except ApiError as err:
            try:
                self._fail(err.status, err.code, err.message)
            except Exception:
                pass
        except Exception:
            traceback.print_exc(file=sys.stderr)
            try:
                self._fail(400, "malformed_request")
            except Exception:
                pass

    # ---- routing -----------------------------------------------------------
    def _route(self, method):
        parsed = urlparse(self.path)
        path = parsed.path or "/"
        if len(path) > 1 and path.endswith("/"):
            path = path[:-1]
        query = parse_qs(parsed.query, keep_blank_values=True)

        if method in ("GET", "HEAD") and path in SCREEN_ROUTES:
            return self._send_asset(200, "text/html; charset=utf-8",
                                    ASSETS[SCREEN_ROUTES[path]])

        if method in ("GET", "HEAD") and path.startswith("/static/"):
            name = path[len("/static/"):]
            content_type = STATIC_TYPES.get(name)
            if content_type is None or name not in ASSETS or not ASSETS[name]:
                raise ApiError(404, "not_found")
            return self._send_asset(200, content_type, ASSETS[name])

        if method in ("GET", "HEAD") and path == "/favicon.ico":
            return self._send_asset(204, "image/x-icon", b"")

        if method == "GET" and path == "/health":
            return self._send(200, {"status": "ok"})

        if method == "POST" and path == "/_test/reset":
            fixture = self._json_object()
            SERVICE.reset(fixture)
            return self._send(204)

        if method == "GET" and path == "/_test/export":
            return self._send(200, SERVICE.export_document())

        if method == "POST" and path == "/_test/import":
            document = self._json_object()
            SERVICE.import_document(document)
            return self._send(204)

        if method == "POST" and path == "/auth/signup":
            status, payload = SERVICE.signup(self._json_object())
            return self._send(status, payload)

        if method == "POST" and path == "/auth/login":
            status, payload = SERVICE.login(self._json_object())
            return self._send(status, payload)

        if method == "GET" and path == "/restaurants":
            return self._send(200, SERVICE.list_restaurants())

        match = REPLANS_RE.match(path)
        if match and method == "POST":
            user_id = self._auth_user()
            key = self._idempotency_key()
            body = self._json_object()
            status, payload = SERVICE.create_replan(
                user_id, key, unquote(match.group(1)), body)
            return self._send(status, payload)

        match = APPLY_RE.match(path)
        if match and method == "POST":
            user_id = self._auth_user()
            key = self._idempotency_key()
            body = self._json_object()
            status, payload = SERVICE.apply_replan(
                user_id, key, unquote(match.group(1)), unquote(match.group(2)), body)
            return self._send(status, payload)

        match = AMEND_RE.match(path)
        if match and method == "POST":
            user_id = self._auth_user()
            key = self._idempotency_key()
            body = self._json_object()
            status, payload = SERVICE.amend_series(
                user_id, key, unquote(match.group(1)), body)
            return self._send(status, payload)

        match = POLICIES_RE.match(path)
        if match and method in ("GET", "POST"):
            restaurant_id = unquote(match.group(1))
            if method == "GET":
                return self._send(200, SERVICE.list_restaurant_policies(restaurant_id))
            user_id = self._auth_user()
            key = self._idempotency_key()
            body = self._json_object()
            status, payload = SERVICE.create_restaurant_policy(
                user_id, key, restaurant_id, body)
            return self._send(status, payload)

        if method == "GET" and path.startswith("/restaurants/"):
            restaurant_id = unquote(path[len("/restaurants/"):])
            if not restaurant_id or "/" in restaurant_id:
                raise ApiError(404, "not_found")
            return self._send(200, SERVICE.get_restaurant(restaurant_id))

        if method == "GET" and path == "/availability":
            params = {
                "restaurant_id": _first(query, "restaurant_id"),
                "date": _first(query, "date"),
                "party_size": _first(query, "party_size"),
                "explain": _first(query, "explain"),
            }
            return self._send(200, SERVICE.availability(params))

        if method == "POST" and path == "/reservation-moves":
            user_id = self._auth_user()
            key = self._idempotency_key()
            body = self._json_object()
            status, payload = SERVICE.moves(user_id, key, body)
            return self._send(status, payload)

        if path == "/series":
            if method != "POST":
                raise ApiError(404, "not_found")
            user_id = self._auth_user()
            key = self._idempotency_key()
            body = self._json_object()
            status, payload = SERVICE.create_series(user_id, key, body)
            return self._send(status, payload)

        match = SERIES_RE.match(path)
        if match:
            if method != "GET":
                raise ApiError(404, "not_found")
            series_id = unquote(match.group(1))
            return self._send(200, SERVICE.get_series(self._optional_user(), series_id))

        if path == "/reservations":
            if method == "GET":
                user_id = self._auth_user()
                return self._send(200, SERVICE.list_reservations(user_id))
            if method == "POST":
                user_id = self._auth_user()
                key = self._idempotency_key()
                body = self._json_object()
                status, payload = SERVICE.create_reservation(user_id, key, body)
                return self._send(status, payload)
            raise ApiError(404, "not_found")

        if path.startswith("/reservations/"):
            rest = path[len("/reservations/"):]
            for suffix, handler in (("/history", SERVICE.get_history),
                                    ("/decision", SERVICE.get_decision)):
                if rest.endswith(suffix):
                    reference = unquote(rest[: -len(suffix)])
                    if method != "GET" or not reference or "/" in reference:
                        raise ApiError(404, "not_found")
                    return self._send(200, handler(self._optional_user(), reference))

            if rest.endswith("/cancel"):
                reference = unquote(rest[: -len("/cancel")])
                if not reference or "/" in reference:
                    raise ApiError(404, "not_found")
                if method != "POST":
                    raise ApiError(404, "not_found")
                user_id = self._auth_user()
                return self._send(200, SERVICE.cancel_reservation(user_id, reference))

            reference = unquote(rest)
            if not reference or "/" in reference:
                raise ApiError(404, "not_found")
            if method == "GET":
                user_id = self._auth_user()
                return self._send(200, SERVICE.get_reservation(user_id, reference))
            if method == "PATCH":
                user_id = self._auth_user()
                body = self._json_object()
                return self._send(200, SERVICE.patch_reservation(user_id, reference, body))
            raise ApiError(404, "not_found")

        raise ApiError(404, "not_found")


def _first(query, key):
    values = query.get(key)
    return values[0] if values else None


class Server(ThreadingHTTPServer):
    request_queue_size = 512
    daemon_threads = True
    allow_reuse_address = True


DEMO_FIXTURE = pathlib.Path(__file__).resolve().parent / "demo" / "fixture.json"


def _demo_fixture():
    """The bundled demo fixture, with reservation dates relative to today.

    Entries carry ``days_ahead`` and ``time`` instead of fixed dates so the demo
    bookings are never in the past; those two helper fields are replaced by an
    ordinary ``starts_at_local``.
    """
    fixture = json.loads(DEMO_FIXTURE.read_text(encoding="utf-8"))
    zones = {r["id"]: r["timezone"] for r in fixture["restaurants"]}
    for item in fixture.get("reservations", []):
        today = datetime.now(ZoneInfo(zones[item["restaurant_id"]])).date()
        day = today + timedelta(days=item.pop("days_ahead"))
        item["starts_at_local"] = f"{day.isoformat()}T{item.pop('time')}"
    return fixture


def seed_demo():
    """Load the demo fixture through the same path as POST /_test/reset."""
    if os.environ.get("TABLEKEEPER_DEMO", "1").strip().lower() in ("0", "false", "off", "no"):
        print("demo data disabled (TABLEKEEPER_DEMO=0)", flush=True)
        return
    try:
        SERVICE.reset(_demo_fixture())
        print("demo data loaded", flush=True)
    except Exception as err:  # never fail to start because of demo data
        print(f"demo data not loaded: {err!r}", file=sys.stderr, flush=True)


def main():
    seed_demo()
    port = int(os.environ.get("PORT", "8080"))
    print(f"tablekeeper listening on 0.0.0.0:{port}", flush=True)
    Server(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
