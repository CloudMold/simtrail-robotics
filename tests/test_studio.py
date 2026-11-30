import json
import threading
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

import pytest

from simtrail.server import StudioHandler, WEB


@pytest.fixture
def studio():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(StudioHandler, directory=str(WEB)))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.server_port
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join()


def test_local_trial_and_cross_origin_rejection(studio):
    conn = HTTPConnection("127.0.0.1", studio, timeout=20)
    body = json.dumps({"prompt": "先去蓝站，然后回家", "planner": "direct", "seed": 7})
    conn.request("POST", "/api/run", body, {"Content-Type": "application/json", "Origin": "https://example.org"})
    rejected = conn.getresponse()
    assert rejected.status == 403
    rejected.read()
    conn.request("POST", "/api/run", body, {"Content-Type": "application/json"})
    result = conn.getresponse()
    assert result.status == 200
    record = json.load(result)
    assert record["goals"] == ["blue", "home"]
    assert record["metrics"]["reason"] == "collision"
    assert len(record["fingerprint"]) == 64
    conn.close()
