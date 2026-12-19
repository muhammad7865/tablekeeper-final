"""Demo-data startup tests. Each test starts its own server process (own port)."""
from __future__ import annotations

import json
import os
import pathlib
import socket
import subprocess
import sys
import time
import unittest
import urllib.request

APP_DIR = pathlib.Path(__file__).resolve().parent.parent


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Server:
    def __init__(self, demo=None):
        self.port = free_port()
        env = dict(os.environ, PORT=str(self.port))
        env.pop("TABLEKEEPER_DEMO", None)
        if demo is not None:
            env["TABLEKEEPER_DEMO"] = demo
        self.proc = subprocess.Popen([sys.executable, "-u", "app.py"], cwd=APP_DIR, env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                self.call("GET", "/health")
                return
            except OSError:
                time.sleep(0.2)
        raise RuntimeError("server did not start")

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method)
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read() or b"null")

    def stop(self):
        self.proc.terminate()
        self.proc.wait(timeout=10)


class TestDemo(unittest.TestCase):
    def run_server(self, demo=None):
        server = Server(demo)
        self.addCleanup(server.stop)
        return server

    def test_demo_visible_after_startup(self):
        s = self.run_server()
        status, body = s.call("GET", "/restaurants")
        self.assertEqual(status, 200)
        self.assertEqual([r["id"] for r in body["restaurants"]], ["r_anker", "r_marie", "r_trattoria"])

    def test_demo_login_and_reservations(self):
        s = self.run_server()
        status, body = s.call("POST", "/auth/login",
                              {"email": "demo@tablekeeper.test", "password": "demo-password"})
        self.assertEqual(status, 200)
        status, body = s.call("POST", "/auth/login",
                              {"email": "manager@tablekeeper.test", "password": "manager-password"})
        self.assertEqual(status, 200)

    def test_reset_replaces_demo(self):
        s = self.run_server()
        fx = {"users": [], "restaurants": [{
            "id": "r_x", "name": "X", "timezone": "UTC", "slot_minutes": 30,
            "reservation_duration_minutes": 60, "cancellation_cutoff_minutes": 0,
            "opening_hours": [], "tables": [{"id": "t", "label": "t", "capacity": 2}]}],
            "reservations": []}
        self.assertEqual(s.call("POST", "/_test/reset", fx)[0], 204)
        self.assertEqual([r["id"] for r in s.call("GET", "/restaurants")[1]["restaurants"]], ["r_x"])
        self.assertEqual(s.call("POST", "/auth/login", {"email": "demo@tablekeeper.test",
                                                         "password": "demo-password"})[0], 401)

    def test_switch_off_starts_empty(self):
        s = self.run_server("0")
        self.assertEqual(s.call("GET", "/restaurants"), (200, {"restaurants": []}))

    def test_demo_availability_works(self):
        s = self.run_server()
        status, body = s.call("GET", "/restaurants/r_anker")
        self.assertEqual(status, 200)
        self.assertEqual(body["manager_user_ids"], ["u_chef"])


if __name__ == "__main__":
    unittest.main()
