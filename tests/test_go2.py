import hashlib
import importlib.util
import io

import pytest

from simtrail import go2


def test_fetch_repairs_bad_cache_and_checks_digest(monkeypatch, tmp_path):
    payload = b"a fixed public test asset"
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setenv("SIMTRAIL_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(go2, "FILES", {"sample": ("https://example.org/fixture", digest)})
    calls = []

    def response(request, timeout):
        calls.append(request.full_url)
        return io.BytesIO(payload)

    monkeypatch.setattr(go2.urllib.request, "urlopen", response)
    assert not go2.assets_available()
    file = go2.fetch_assets() / "sample"
    assert file.read_bytes() == payload
    assert go2.assets_available()
    go2.fetch_assets()
    assert len(calls) == 1
    file.write_bytes(b"corrupt")
    assert not go2.assets_available()
    go2.fetch_assets()
    assert file.read_bytes() == payload
    assert len(calls) == 2


@pytest.mark.skipif(
    importlib.util.find_spec("torch") is None or not go2.assets_available(),
    reason="opt-in simulation requires the Go2 extra and python -m simtrail.go2 fetch",
)
def test_go2_uses_measured_articulated_motion():
    from simtrail.world import make_world

    world = make_world(7)
    world["obstacles"] = []
    robot = go2.Go2(world)
    x0, y0, _ = robot.pose()
    initial = robot.joint_positions()
    assert len(initial) == len(robot.joint_names) == robot.model.nu == 12
    for _ in range(125):
        robot.step(0.4, 0.0)
    x, y, _ = robot.pose()
    assert (x-x0)**2 + (y-y0)**2 > 0.25
    assert max(abs(a-b) for a,b in zip(initial, robot.joint_positions())) > 0.03
    assert not robot.fallen and robot.collision_count == 0
