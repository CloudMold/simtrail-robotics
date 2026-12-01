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


def test_local_checkup_evaluates_original_capture_and_refuses_duplicate_keys(studio):
    conn = HTTPConnection("127.0.0.1", studio, timeout=10)
    path = "/api/checkup/evaluate"
    headers = {"Content-Type": "application/json"}
    sample = (WEB / "checkup" / "samples" / "faulty.json").read_bytes()
    for raw, extra, expected in (
        (sample, {"Origin": "https://example.org"}, 403),
        (b'{"unit_id":"a","unit_id":"b"}', {}, 422),
        (sample, {}, 200),
    ):
        conn.request("POST", path, raw, headers | extra)
        response = conn.getresponse()
        assert response.status == expected
        data = json.load(response)
        if expected == 200:
            assert data["source"] == "synthetic" and data["status"] == "FAIL"
            assert any(c["id"] == "joint.right_knee" and c["status"] == "FAIL" for c in data["checks"])
    conn.close()
