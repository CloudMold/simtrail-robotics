"""Loopback-only studio server. GitHub Pages uses the static replay files."""

import json
import sqlite3
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .records import run_mission

WEB = Path(__file__).with_name("web")
RUN_SLOT = threading.BoundedSemaphore(1)


def available_robots():
    from .go2 import assets_available
    robots = ["rover", "rover-wide"]
    if find_spec("torch") is not None and assets_available():
        robots.append("go2")
    return robots


class StudioHandler(SimpleHTTPRequestHandler):
    def send_json(self, status, obj):
        data = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        host = self.headers.get("Host")
        port = self.server.server_port
        return host in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def do_GET(self):
        if not self.valid_host():
            return self.send_json(403, {"error": "Use the local studio address."})
        url = urlsplit(self.path)
        station = getattr(self.server, "station", None)
        if url.path == "/api/station":
            return self.send_json(200, station.describe() if station else {"configured": False})
        if url.path in ("/api/station/history", "/api/station/record"):
            if not station:
                return self.send_json(409, {"error": "Start a local station with --plan."})
            try:
                query = parse_qs(url.query)
                if url.path == "/api/station/record":
                    return self.send_json(200, station.record(query.get("id", [""])[0]))
                unit = query.get("unit", [""])[0]
                return self.send_json(200, {"records": station.records(unit)})
            except (ValueError, sqlite3.Error) as exc:
                return self.send_json(422, {"error": str(exc)})
        if station and url.path == "/" and not url.query:
            self.send_response(302)
            self.send_header("Location", "/station/")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        if url.path == "/api/status":
            return self.send_json(200, {"robots": available_robots(), "mode": "local", "checkup": True})
        super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        custom = path in ("/api/station/evaluate", "/api/station/run", "/api/station/retest")
        if not custom and path not in ("/api/run", "/api/checkup/evaluate"):
            return self.send_json(404, {"error": "Unknown endpoint."})
        origin = self.headers.get("Origin")
        if not self.valid_host() or (origin and origin != "http://" + self.headers["Host"]):
            return self.send_json(403, {"error": "Only requests from the local studio are accepted."})
        if self.headers.get_content_type() != "application/json":
            return self.send_json(415, {"error": "Send a JSON object."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            maximum = 4096 if path == "/api/run" else 2_000_000
            if not 1 <= size <= maximum:
                return self.send_json(413, {"error": f"Request must contain 1–{maximum} bytes."})
            raw = self.rfile.read(size)
            if custom:
                from .intake import parse_input
                station = getattr(self.server, "station", None)
                if station is None:
                    return self.send_json(409, {"error": "Start a local station with --plan."})
                return self.send_json(200, station.inspect(path.rsplit("/", 1)[-1], parse_input(raw)))
            if path == "/api/checkup/evaluate":
                from .inspection import evaluate
                from .intake import parse_input
                params = parse_input(raw)
                if not isinstance(params, dict):
                    raise ValueError("Expected an inspection capture JSON object.")
                return self.send_json(200, evaluate(params))
            params = json.loads(raw)
            if not isinstance(params, dict) or "prompt" not in params or params.keys() - {"prompt", "robot", "planner", "seed"}:
                raise ValueError("Expected prompt and optional robot, seed and planner.")
            if params.get("robot") == "go2" and "go2" not in available_robots():
                return self.send_json(409, {"error": "Install the go2 extra and fetch its public assets first."})
            if not RUN_SLOT.acquire(blocking=False):
                return self.send_json(429, {"error": "Another trial is running. Try again when it finishes."})
            try:
                result = run_mission(**params)
            finally:
                RUN_SLOT.release()
        except (ValueError, TypeError, sqlite3.Error, RecursionError) as exc:
            return self.send_json(422, {"error": str(exc)})
        except (RuntimeError, OSError) as exc:
            return self.send_json(503, {"error": str(exc)})
        return self.send_json(200, result)


def serve(port, *, station=None):
    handler = partial(StudioHandler, directory=str(WEB))
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        server.station = station
        print(f"SimTrail studio: http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
