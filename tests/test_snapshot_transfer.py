import hashlib
import json
import sys
from pathlib import Path
from runpy import run_path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
receiver = run_path(str(ROOT / "scripts/replay_offline_snapshot.py"))["main"]


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    path = tmp_path_factory.mktemp("handoff") / "demo"
    import subprocess

    subprocess.run(
        [sys.executable, str(ROOT / "examples/assembly-review/generate.py"), str(path)],
        check=True,
        capture_output=True,
    )
    return path


def make_archive(path, case, snap, *, location=None):
    with ZipFile(path, "x", ZIP_DEFLATED) as z:
        for f in snap.iterdir():
            z.write(f, "snapshot/" + f.name)
        for name in ("ledger.sqlite", "stations.json", "geometry", "actuator"):
            member = case / name
            if name == "stations.json" and location is not None:
                z.writestr(name, json.dumps(location))
            elif member.is_dir():
                for f in sorted(member.rglob("*")):
                    if f.is_file():
                        z.write(f, f.relative_to(case))
            else:
                z.write(member, name)
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("case", "state", "exit_code"),
    [("03-repaired", "UNCHANGED", 0), ("04-relapse", "CHANGED", 1)],
)
def test_receiver_recovers_current_evidence(
    tmp_path, example, case, state, exit_code, capsys
):
    original = example / "03-repaired"
    data = tmp_path / "delivery.zip"
    pin = make_archive(data, example / case, original / "snapshot")
    dest = tmp_path / "new station"
    args = [
        str(data),
        "--out",
        str(dest),
        "--expect-zip-sha256",
        pin,
        "--expect-receipt-sha256",
        (original / "snapshot.sha256").read_text().strip(),
    ]
    assert receiver(args) == exit_code
    view = json.loads((dest / "recheck.json").read_bytes())
    assert (
        view["review_comparison"] == state and view["snapshot_integrity"] == "VERIFIED"
    )
    html = (dest / "current.html").read_text("utf-8")
    assert ("geometry-relapse" in html) == (state == "CHANGED")
    assert receiver(args) == 2
    assert "unused destination" in capsys.readouterr().err


def test_existing_external_paths_and_wrong_pin_are_not_admitted(tmp_path, example):
    base = example / "03-repaired"
    data = tmp_path / "sample.zip"
    pin = make_archive(
        data,
        base,
        base / "snapshot",
        location={"line": {"ledger": "~/archive.sqlite", "evidence_root": "."}},
    )
    out = tmp_path / "restore"
    for expected in (pin, "0" * 64):
        assert (
            receiver(
                [
                    str(data),
                    "--expect-zip-sha256",
                    expected,
                    "--expect-receipt-sha256",
                    (base / "snapshot.sha256").read_text().strip(),
                    "--out",
                    str(out),
                ]
            )
            == 2
        )
        assert not out.exists()
