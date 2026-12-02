import hashlib
import json
import sys
from pathlib import Path
from subprocess import run

from simtrail.cli import main


def test_published_cut_and_printable_evidence_use_the_registered_files(
    tmp_path, capsys
):
    repo = Path(__file__).resolve().parents[1]
    root = tmp_path / "cut"
    run(
        [sys.executable, str(repo / "examples/mesh-section/generate.py"), str(root)],
        check=True,
        capture_output=True,
    )
    assert (root / "near-base.html").read_bytes() == (
        repo / "simtrail/web/mesh-section/index.html"
    ).read_bytes()
    left, right = root / "carrier.stl", root / "inclined-tab.stl"
    args = [
        "mesh",
        "section",
        str(left),
        str(right),
        "--unit",
        "mm",
        "--expect-left-sha256",
        hashlib.sha256(left.read_bytes()).hexdigest(),
        "--expect-right-sha256",
        hashlib.sha256(right.read_bytes()).hexdigest(),
    ]
    assert main([*args, "--z", "6", "--include-segments"]) == 0
    measured = json.loads(capsys.readouterr().out)
    assert measured["distance"] == 4 and measured["sections"]["left"]["segments"]
    assert main([*args, "--z", "0"]) == 3
    uncertain = json.loads(capsys.readouterr().out)
    assert uncertain["status"] == "INCONCLUSIVE" and uncertain["distance"] is None
    html = tmp_path / "offline.html"
    assert (
        main(
            [
                *args,
                "--z",
                "2",
                "--format",
                "html",
                "--left-label",
                "Bracket <upper>",
                "--out",
                str(html),
            ]
        )
        == 0
    )
    assert "&lt;upper&gt;" in html.read_text()
    before = html.read_bytes()
    assert main([*args, "--z", "6", "--format", "html", "--out", str(html)]) == 2
    assert html.read_bytes() == before
    other = tmp_path / "bad.json"
    assert main([*args[:-1], "0" * 64, "--z", "2", "--out", str(other)]) == 2
    assert not other.exists()
