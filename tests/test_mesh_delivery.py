import hashlib
import json
import shutil

import pytest
from test_quality_mesh import TETRA, O, X, stl

from simtrail import cli, mesh_delivery
from simtrail.mesh_repair import repair


def raw(document):
    return (json.dumps(document, indent=2) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def package(tmp_path):
    base, overlay = tmp_path / "trusted", tmp_path / "overlay"
    for folder in (base, overlay):
        (folder / "parts").mkdir(parents=True)
    change = "parts/bracket.stl"
    keep = "cover.STL"
    stl(base / change, [*TETRA, (O, O, X)])
    # A second, distinct baseline part; its content must remain byte-identical.
    stl(base / keep, TETRA)
    with (base / keep).open("r+b") as stream:
        stream.write(b"cover")
    edits = tmp_path / "edits.json"
    edits.write_bytes(raw(repair(base / change, overlay / change)))
    plan = mesh_delivery.build_manifest(base, [keep], [(change, edits)])
    return base, overlay, change, keep, edits, plan


def test_mesh_delivery_complete_overlay_and_relocated_standalone_manifest(
    tmp_path, package, capsys
):
    base, overlay, change, keep, edits, original = package
    manifest = tmp_path / "delivery.json"
    assert (
        cli.main(
            [
                "mesh-delivery",
                "manifest",
                "--baseline",
                str(base),
                "--unchanged",
                keep,
                "--repair",
                change,
                str(edits),
                "--out",
                str(manifest),
            ]
        )
        == 0
    )
    digest = sha(manifest.read_bytes())
    assert digest in capsys.readouterr().out
    assert json.loads(manifest.read_bytes()) == original
    assert str(tmp_path) not in manifest.read_text()
    edits.unlink()
    moved = tmp_path / "moved"
    base.rename(moved)
    for mode in ("overlay", "complete"):
        if mode == "complete":
            shutil.copyfile(moved / keep, overlay / keep)
        out = tmp_path / f"{mode}.json"
        args = [
            "mesh-delivery",
            "verify",
            str(manifest),
            "--baseline",
            str(moved),
            "--candidate",
            str(overlay),
            "--mode",
            mode,
            "--expect-manifest-sha256",
            digest,
            "--out",
            str(out),
        ]
        assert cli.main(args) == 0
        report = json.loads(out.read_bytes())
        assert (
            report["status"] == "VERIFIED"
            and report["scope"] == "digital_stl_files_only"
        )
        assert (
            report["manifest_pin_status"] == "MATCHED"
            and report["manifest_sha256"] == digest
        )
        by_path = {v["path"]: v for v in report["parts"]}
        assert by_path[change]["verification"] == "independent_local_repair"
        assert by_path[change]["candidate_sha256"] == sha(
            (overlay / change).read_bytes()
        )
        assert by_path[keep]["source_sha256"] == by_path[keep]["candidate_sha256"]
        assert by_path[keep]["origin"] == (
            "inherited_baseline" if mode == "overlay" else "candidate_complete"
        )
        assert report["candidate_stls"] == (1 if mode == "overlay" else 2)
        assert report["replay"][-1] == digest
    assert (
        cli.main(
            [
                "mesh-delivery",
                "verify",
                str(manifest),
                "--baseline",
                str(moved),
                "--candidate",
                str(overlay),
                "--mode",
                "complete",
                "--expect-manifest-sha256",
                "f" * 64,
            ]
        )
        == 2
    )


@pytest.mark.parametrize(
    "problem",
    [
        "missing",
        "extra",
        "swap",
        "duplicate",
        "edited_original",
        "missing_original",
        "undeclared_overlay",
    ],
)
def test_bad_inventories_and_content_do_not_verify(package, problem):
    base, overlay, change, keep, _, plan = package
    shutil.copyfile(base / keep, overlay / keep)
    mode = "complete"
    if problem == "missing":
        (overlay / keep).unlink()
    elif problem == "extra":
        shutil.copyfile(base / keep, overlay / "spare.stl")
    elif problem == "swap":
        a, b = (overlay / change).read_bytes(), (overlay / keep).read_bytes()
        (overlay / change).write_bytes(b)
        (overlay / keep).write_bytes(a)
    elif problem == "duplicate":
        shutil.copyfile(overlay / change, overlay / keep)
    elif problem == "edited_original":
        (base / keep).write_bytes(b"later different file")
    elif problem == "missing_original":
        (base / keep).unlink()
    elif problem == "undeclared_overlay":
        mode = "overlay"
        (overlay / keep).write_bytes(b"unexpected overlay part")
    report = mesh_delivery.verify_delivery(
        raw(plan), baseline=base, candidate=overlay, mode=mode
    )
    assert report["status"] == "UNVERIFIED"
    by_path = {v["path"]: v for v in report["parts"]}
    if problem == "extra":
        assert report["issues"] == [
            {"code": "unexpected_candidate_stl", "path": "spare.stl"}
        ]
    elif problem == "swap":
        assert all(r["status"] == "UNVERIFIED" for r in report["parts"])
    elif problem == "missing_original":
        assert (
            by_path[keep]["source_sha256"] is None and by_path[keep]["candidate_sha256"]
        )
    elif problem == "undeclared_overlay":
        assert (
            by_path[keep]["origin"] == "unexpected_overlay_file"
            and by_path[keep]["status"] == "UNVERIFIED"
        )
    else:
        assert by_path[keep]["status"] == "UNVERIFIED"


def test_inventory_validation_and_independent_replay(package):
    base, overlay, change, keep, edit_path, plan = package
    for unchanged, repairs in [
        ([], [(change, edit_path)]),
        ([keep, keep], [(change, edit_path)]),
        (["../bad.stl"], []),
    ]:
        with pytest.raises(ValueError):
            mesh_delivery.build_manifest(base, unchanged, repairs)
    forged = next(p for p in plan["parts"] if p["action"] == "repair")
    # Even a self-consistent outer manifest digest and correct candidate digest
    # cannot authorize a local edit that does not replay from the original.
    claim = json.loads(forged["edit_manifest"])
    claim["removed_repeated_face_indices"] = []
    forged["edit_manifest"] = raw(claim).decode()
    forged["edit_manifest_sha256"] = sha(raw(claim))
    encoded = raw(plan)
    checked = mesh_delivery.verify_delivery(
        encoded,
        baseline=base,
        candidate=overlay,
        mode="overlay",
        expected_manifest_sha256=sha(encoded),
    )
    assert checked["status"] == "UNVERIFIED"
    assert (
        next(p for p in checked["parts"] if p["path"] == change)["status"]
        == "UNVERIFIED"
    )
    (overlay / "alias.stl").symlink_to(base / keep)
    with pytest.raises(ValueError, match="regular file"):
        mesh_delivery.verify_delivery(
            encoded, baseline=base, candidate=overlay, mode="overlay"
        )


def test_explicit_standard_part_copies_verify_by_path_but_cannot_replace_another_part(
    package,
):
    base, candidate, change, keep, edit_path, _ = package
    duplicate = "nested/second-cover.stl"
    for root in (base, candidate):
        (root / "nested").mkdir()
        shutil.copyfile(base / keep, root / duplicate)
    shutil.copyfile(base / keep, candidate / keep)
    manifest = mesh_delivery.build_manifest(
        base, [duplicate, keep], [(change, edit_path)]
    )
    encoded = raw(manifest)
    valid = mesh_delivery.verify_delivery(
        encoded, baseline=base, candidate=candidate, mode="complete"
    )
    alias = {"sha256": sha((base / keep).read_bytes()), "paths": [keep, duplicate]}
    assert valid["status"] == "VERIFIED" and valid["content_aliases"] == [alias]
    assert valid["declared_stls"] == 3 and valid["candidate_stls"] == 3
    shutil.copyfile(candidate / change, candidate / duplicate)
    invalid = mesh_delivery.verify_delivery(
        encoded, baseline=base, candidate=candidate, mode="complete"
    )
    rows = {r["path"]: r for r in invalid["parts"]}
    assert (
        invalid["status"] == "UNVERIFIED"
        and rows[duplicate]["reason"] == "unchanged_sha256_mismatch"
    )
    assert rows[keep]["status"] == rows[change]["status"] == "VERIFIED"
