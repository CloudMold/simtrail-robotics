"""Drive the private station through its published HTTP and CLI entry points."""

import json
import shutil
import threading
from contextlib import contextmanager
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

import pytest

from simtrail import cli
from simtrail.server import WEB, StudioHandler
from simtrail.station import Station


@pytest.fixture
def package(tmp_path):
    example = Path(__file__).resolve().parents[1] / "examples" / "private-station"
    return Path(shutil.copytree(example, tmp_path / "workstation"))


@contextmanager
def studio(station=None):
    handler = partial(StudioHandler, directory=str(WEB))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as httpd:
        httpd.station = station
        thread = threading.Thread(
            target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        thread.start()
        try:
            yield httpd.server_port
        finally:
            httpd.shutdown()
            thread.join(timeout=5)


def request(port, path, document=None, *, headers=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        body = None if document is None else json.dumps(document).encode()
        hdr = {"Content-Type": "application/json"} if body is not None else {}
        conn.request(
            "GET" if body is None else "POST", path, body, headers=hdr | (headers or {})
        )
        response = conn.getresponse()
        raw = response.read()
        value = (
            json.loads(raw)
            if response.headers.get_content_type() == "application/json"
            else raw
        )
        return response.status, response.headers, value
    finally:
        conn.close()


def read(path):
    return json.loads(path.read_text())


def test_local_station_from_first_inspection_to_repair_and_reopen(package, capsys):
    plan = package / "plan.json"
    ledger = package / "station.sqlite"
    before, after = (read(package / f"{name}.json") for name in ("before", "after"))
    query = "/api/station/history?" + urlencode({"unit": before["unit_id"]})
    config = Station.open(plan, package / "evidence", ledger)
    with studio(config) as port:
        status, headers, _ = request(port, "/")
        assert status == 302 and headers["Location"] == "/station/"
        status, _, page = request(port, "/station/")
        assert status == 200 and b"app.js" in page
        status, _, setup = request(port, "/api/station")
        assert status == 200 and setup["writable"] and setup["configured"]
        assert setup["plan"] == read(plan)
        assert setup["template"]["plan_sha256"] == before["plan_sha256"]
        assert str(package) not in json.dumps(setup)
        origin = {"Origin": f"http://127.0.0.1:{port}"}
        status, _, evaluation = request(
            port, "/api/station/evaluate", before, headers=origin
        )
        assert status == 200 and evaluation["status"] == "FAIL"
        assert not ledger.exists()
        assert request(port, query)[2] == {"records": []}
        status, _, first = request(port, "/api/station/run", before, headers=origin)
        assert status == 200 and first["report"] == evaluation
        retest = {
            "capture": after,
            "against": first["record_id"],
            "action": "Adjusted fixture",
        }
        status, _, second = request(port, "/api/station/retest", retest, headers=origin)
        assert status == 200 and second["report"]["status"] == "PASS"
        assert second["parent_id"] == first["record_id"]
        assert second["comparison"]["resolved"] == ["dial.center"]

    record_url = "/api/station/record?" + urlencode({"id": second["record_id"]})
    with studio(Station.open(plan, package / "evidence", ledger)) as port:
        status, _, listing = request(port, query)
        assert status == 200 and [r["status"] for r in listing["records"]] == [
            "FAIL",
            "PASS",
        ]
        status, headers, stored = request(port, record_url)
        assert status == 200 and stored == second
        assert headers["Cache-Control"] == "no-store"
    assert cli.main(["intake", "show", second["record_id"], "--db", str(ledger)]) == 0
    assert json.loads(capsys.readouterr().out) == second

    revised = read(plan)
    revised["checks"][0]["label"] = "Revised indicator"
    plan.write_text(json.dumps(revised))
    with studio(Station.open(plan, package / "evidence", ledger)) as port:
        assert request(port, query)[2] == {"records": []}
        status, _, denied = request(port, record_url)
        assert 400 <= status < 500 and "capture" not in denied


def test_station_evidence_root_matches_cli_and_ignores_capture_overrides(
    package, capsys
):
    plan = package / "plan.json"
    capture_path = package / "after.json"
    after = read(capture_path)
    for root, expected, exit_code in [
        (None, "INCONCLUSIVE", 3),
        (package / "evidence", "PASS", 0),
    ]:
        extra = ["--evidence-root", str(root)] if root else []
        assert (
            cli.main(
                ["intake", "evaluate", str(capture_path), "--plan", str(plan), *extra]
            )
            == exit_code
        )
        report = json.loads(capsys.readouterr().out)
        with studio(Station.open(plan, root)) as port:
            status, _, result = request(port, "/api/station/evaluate", after)
            assert status == 200 and result == report and result["status"] == expected
            assert not request(port, "/api/station")[2]["writable"]
            assert request(port, "/api/station/run", after)[0] == 422
            status, _, invalid = request(
                port,
                "/api/station/evaluate",
                dict(after, evidence_root=str(package / "evidence")),
            )
            assert status == 200 and invalid["status"] == "INCONCLUSIVE"

    # The exact bytes are present beside the configured directory.
    # A relative reference must still stay inside that directory.
    outside = package / "outside.json"
    shutil.copyfile(package / "evidence" / "after.json", outside)
    for obs in after["observations"].values():
        obs["evidence"]["ref"] = "../outside.json"
    with studio(Station.open(plan, package / "evidence")) as port:
        result = request(port, "/api/station/evaluate", after)[2]
        assert result["status"] == "INCONCLUSIVE"
        assert all(
            row["evidence"]["status"] == "UNVERIFIED" for row in result["checks"]
        )


def test_station_checks_host_and_origin_before_writing(package):
    ledger = package / "station.sqlite"
    station = Station.open(package / "plan.json", package / "evidence", ledger)
    after = read(package / "after.json")
    with studio(station) as port:
        wrong_host = {"Host": f"invalid.example:{port}"}
        wrong_origin = {"Origin": "https://invalid.example"}
        assert request(port, "/api/station", headers=wrong_host)[0] == 403
        assert request(port, "/api/station/run", after, headers=wrong_host)[0] == 403
        assert request(port, "/api/station/run", after, headers=wrong_origin)[0] == 403
        assert not ledger.exists()


def test_station_refuses_private_paths_inside_served_directory(package):
    plan = package / "plan.json"
    with pytest.raises(ValueError, match="static"):
        Station.open(WEB / "index.html")
    with pytest.raises(ValueError, match="static"):
        Station.open(plan, WEB)
    with pytest.raises(ValueError, match="static"):
        Station.open(plan, package, WEB / "station.sqlite")
    with pytest.raises(ValueError):
        Station.open(None, ledger=package / "station.sqlite")


def test_default_studio_serves_examples_without_private_station():
    assert Station.open(None) is None
    with studio() as port:
        assert request(port, "/api/station")[2] == {"configured": False}
        assert request(port, "/")[0] == 200
        assert request(port, "/api/status")[2]["mode"] == "local"
        assert request(port, "/api/station/history?unit=EXAMPLE-001")[0] == 409
        assert request(port, "/api/station/run", {})[0] == 409
        status, _, existing = request(
            port,
            "/api/checkup/evaluate",
            read(WEB / "checkup" / "samples" / "faulty.json"),
        )
        assert status == 200 and existing["status"] == "FAIL"
