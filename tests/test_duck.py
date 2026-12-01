import hashlib
import importlib.util
import io
import json
from pathlib import Path

import pytest

from simtrail import duck


def test_fetch_checks_content_and_repairs_cached_file(tmp_path, monkeypatch):
    data = b"public fixture"
    h = hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(duck, "FILES", {"example": ("https://example.org/fixture", h)})
    calls = []

    def request(url, timeout):
        calls.append(url)
        return io.BytesIO(data)

    monkeypatch.setattr(duck, "urlopen", request)
    duck.fetch(tmp_path)
    duck.fetch(tmp_path)
    assert len(calls) == 1
    (tmp_path / "example").write_bytes(b"damaged")
    duck.fetch(tmp_path)
    assert len(calls) == 2 and (tmp_path / "example").read_bytes() == data
    with pytest.raises(ValueError, match="SHA-256"):
        duck.verified(b"damaged", h, "example")


def test_published_matrix_and_terminal_measurements():
    demo = Path(duck.__file__).parent / "web" / "duck" / "trial.json"
    result = json.loads(demo.read_text())
    assert result["schema"] == "simtrail.duck-delay/1"
    assert [(t["speed_mps"], t["delay_ms"]) for t in result["trials"]] == [
        (s, d) for s in duck.SPEEDS for d in duck.DELAYS
    ]
    assert {n: v["sha256"] for n, v in result["source"].items()} == {
        n: h for n, (_, h) in duck.FILES.items()
    }
    for trial in result["trials"]:
        frames = trial["frames"]
        assert frames[0]["t"] == 0 and frames[-1]["t"] == trial["end_s"]
        assert all(a["t"] < b["t"] for a, b in zip(frames, frames[1:]))
        last = frames[-1]
        assert (
            abs(
                last["points"]["trunk"][0]
                - frames[0]["points"]["trunk"][0]
                - trial["forward_m"]
            )
            <= 1.1e-5
        )
        if trial["outcome"] == "fell":
            assert trial["fall_s"] == last["t"]
            assert (
                last["tilt_deg"] >= duck.FALL_TILT
                or last["points"]["trunk"][2] < duck.FALL_HEIGHT
            )
        else:
            assert trial["outcome"] == "finished" and trial["fall_s"] is None
            assert (
                trial["end_s"] == duck.DURATION
                and trial["max_tilt_deg"] < duck.FALL_TILT
            )


@pytest.mark.skipif(
    importlib.util.find_spec("onnxruntime") is None
    or not all((duck.cache_dir() / f).is_file() for f in duck.FILES),
    reason="requires optional duck extra and pinned local assets",
)
def test_fresh_cpu_trials_reproduce_reference_pair():
    demo = Path(duck.__file__).parent / "web" / "duck" / "trial.json"
    archived = json.loads(demo.read_text())["trials"]
    model, actor = duck.load(duck.cache_dir())
    for delay in (0, 160):
        reference = next(
            t for t in archived if t["speed_mps"] == 0.12 and t["delay_ms"] == delay
        )
        actual = duck.trial(model, actor, 0.12, delay)
        assert actual["outcome"] == reference["outcome"]
        assert actual["end_s"] == pytest.approx(reference["end_s"], abs=0.06)
        assert actual["forward_m"] == pytest.approx(reference["forward_m"], abs=0.025)
