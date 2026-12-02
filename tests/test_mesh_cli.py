import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

from test_mesh_repair import SEAM, TETRA, write

from simtrail.cli import main
from simtrail.mesh_cli import prepare


def test_mesh_cli_replays_and_keeps_previous_bundle(tmp_path, capsys):
    src = tmp_path / "part.stl"
    out = tmp_path / "new"
    write(src, SEAM)
    raw = src.read_bytes()
    h = hashlib.sha256(raw).hexdigest()
    cmd = ["mesh", "repair", str(src), "--out", str(out), "--expect-source-sha256"]
    assert main([*cmd, "0" * 64]) == 2 and not out.exists()
    assert main([*cmd, h]) == 0
    generated = json.loads(capsys.readouterr().out)["verification"]
    candidate = out / "candidate.stl"
    argv = [
        "mesh",
        "verify",
        str(src),
        str(candidate),
        "--edits",
        str(out / "edits.json"),
        "--expect-source-sha256",
        h,
    ]
    assert (
        main(argv + ["--expect-candidate-sha256", generated["candidate_sha256"]]) == 0
    )
    assert (
        json.loads(capsys.readouterr().out)
        == json.loads((out / "verification.json").read_bytes())
        == generated
    )
    assert main(argv + ["--expect-candidate-sha256", "1" * 64]) == 2
    assert main([*cmd, h]) == 2 and src.read_bytes() == raw
    assert candidate.stat().st_size > 84


def test_fails_without_partial_bundle_or_racing_overwrite(tmp_path):
    src = tmp_path / "source.stl"
    out = tmp_path / "shared"
    write(src, TETRA[:-1])
    assert main(["mesh", "repair", str(src), "--out", str(out)]) == 2
    assert not out.exists()
    write(src, SEAM)

    def attempt():
        try:
            return prepare(src, out)["candidate_sha256"]
        except (ValueError, FileExistsError):
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(attempt) for _ in range(2)]
    assert sum(f.result() is not None for f in futures) == 1
    assert sorted(f.name for f in out.iterdir()) == [
        "candidate.stl",
        "edits.json",
        "verification.json",
    ]
