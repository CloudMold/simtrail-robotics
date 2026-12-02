"""Build and replay fictional incoming inspections of a pair of handed step blocks."""

import argparse
import hashlib
import io
import json
import struct
import zlib
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from simtrail import dimensional
from simtrail.cli import main as cli

SPECIMEN = {
    "unit_id": "example-assembly",
    "piece_id": "example-left-piece-01",
    "lot_id": "example-lot-A",
}
SPANS = {"x": 32, "y": 14, "z": 8}
SCENARIOS = {
    "before": ("32.21", "32.24"),
    "after": ("32.01", "32.02"),
    "pending": ("32.01", "32.02"),
    "split": ("32.20", "31.98"),
    "boundary": ("32.09", "32.10"),
}


def save(root, ref, payload):
    path = root / ref
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(payload, bytes):
        payload = (json.dumps(payload, indent=2) + "\n").encode()
    with path.open("xb") as stream:
        stream.write(payload)
    return {"ref": ref, "sha256": hashlib.sha256(payload).hexdigest()}


def step_block(side):
    # Four occupied rectangular cells. Only their exterior faces become facets.
    cells = {(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)}
    grid = ((0, 9, 32), (0, 5, 14), (0, 4, 8))
    facets = []
    for cell in sorted(cells):
        for axis in range(3):
            for sign in (-1, 1):
                neighbor = list(cell)
                neighbor[axis] += sign
                if tuple(neighbor) in cells:
                    continue
                quad = []
                for u, v in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    idx = list(cell)
                    idx[axis] += int(sign > 0)
                    idx[(axis + 1) % 3] += u
                    idx[(axis + 2) % 3] += v
                    point = [grid[d][i] for d, i in enumerate(idx)]
                    if side == "right":
                        point[0] = SPANS["x"] - point[0]
                    quad.append(point)
                if (sign < 0) != (side == "right"):
                    quad.reverse()
                normal = [0, 0, 0]
                normal[axis] = -sign if side == "right" and axis == 0 else sign
                for a, b, c in ((0, 1, 2), (0, 2, 3)):
                    facets.append(
                        struct.pack("<12fH", *normal, *quad[a], *quad[b], *quad[c], 0)
                    )
    header = f"SimTrail original synthetic stepped coupon {side}".encode().ljust(
        80, b" "
    )
    return header + struct.pack("<I", len(facets)) + b"".join(facets)


def setup_image(run_no, axis_no, repeat):
    """Draw the two jaws and a cartoon of the block; these PNGs are illustrations."""

    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data))
        )

    width, height = 96, 48
    pixels = [bytearray([245] * width) for _ in range(height)]
    left = 9 + run_no * 2 + repeat
    bottom = 33 - repeat * 2
    span = (60, 35, 22)[axis_no]
    for y in range(bottom - 18, bottom):
        top_step = span // 3 if y < bottom - 7 else span
        x = left if repeat == 0 else left + span - top_step
        pixels[y][x : x + top_step] = bytes([100 + 16 * axis_no]) * top_step
    for y in range(bottom - 21, bottom + 3):
        pixels[y][left - 2 : left] = b"\x26\x26"
        pixels[y][left + span : left + span + 2] = b"\x26\x26"
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
    png += chunk(b"tEXt", b"Description\x00Synthetic placement illustration")
    png += chunk(b"IDAT", zlib.compress(b"".join(b"\0" + row for row in pixels)))
    return png + chunk(b"IEND", b"")


def command(*args, accepted=(0,)):
    output = io.StringIO()
    with redirect_stdout(output):
        code = cli([str(arg) for arg in args])
    if code not in accepted:
        raise ValueError(f"simtrail {' '.join(map(str, args[:2]))} exited {code}")
    return json.loads(output.getvalue()) if output.getvalue().strip() else None


def plan_for(cad, *, side="left", pending=False):
    return {
        "schema": dimensional.PLAN,
        "source": "synthetic",
        "profile": "example-step-block",
        "part_id": "stepped-coupon",
        "side": side,
        "hardware_revision": "example-r1",
        "fixture_id": "example-flat-datum",
        "fixture_revision": "1",
        "instrument_id": "example-caliper",
        "uncertainty_nm": 20_000,
        "cad": cad,
        "axes": [
            {
                "axis": axis,
                "min_setups": 2,
                "lower_nm": None if pending else span * 1_000_000 - 100_000,
                "upper_nm": None if pending else span * 1_000_000 + 100_000,
                "basis": "Awaiting limits."
                if pending
                else "Fictional absolute envelope for the demo coupon.",
                "measurement_instruction": (
                    f"Span the outermost faces perpendicular to the {axis.upper()} axis. "
                    "Lift and independently reseat the part for the second measurement."
                ),
            }
            for axis, span in SPANS.items()
        ],
    }


def materials(root, plan):
    def descriptor(name, fields, note):
        artifact = save(
            root,
            f"materials/{name}.txt",
            (
                "SYNTHETIC EXERCISE. No physical part, approval or instrument calibration.\n"
                + note
                + "\n"
            ).encode(),
        )
        return save(
            root,
            f"materials/{name}.json",
            {
                "schema": f"simtrail.dimensional-{name}/1",
                **fields,
                "artifact": artifact,
            },
        )

    cad = plan["cad"]
    dispatch = descriptor(
        "dispatch",
        {
            **SPECIMEN,
            **{k: plan[k] for k in ("part_id", "side", "hardware_revision")},
            "cad_sha256": cad["sha256"],
            "unit": cad["unit"],
            "axis_scale": cad["axis_scale"],
        },
        "Example left blank dispatched at its declared 1:1 millimetre scale.",
    )
    calibration = descriptor(
        "calibration",
        {
            **{
                k: plan[k]
                for k in (
                    "instrument_id",
                    "fixture_id",
                    "fixture_revision",
                    "uncertainty_nm",
                )
            },
            "valid_from": "2025-01-01T00:00:00Z",
            "valid_until": "2025-02-01T00:00:00Z",
        },
        "The example uncertainty model expands each side of each reading by 0.020 mm.",
    )
    tolerance = descriptor(
        "tolerance",
        {
            "plan_sha256": dimensional.plan_digest(plan),
            "approved_by": "simulated-design-owner",
        },
        "Example limits for X/Y/Z are 32.00/14.00/8.00 mm, each with +/-0.10 mm allowance.",
    )
    return {
        "dispatch": dispatch,
        "calibration": calibration,
        "tolerance_approval": tolerance,
    }


def acquire(root, name, run_no, registration, pin, *, x_values=None):
    plan = registration["plan"]
    when = f"2025-01-10T10:{run_no:02}:00Z"
    capture = dimensional.template(plan)
    capture.update(**SPECIMEN, run_id=registration["run_id"], recorded_at=when)
    values = {"x": SCENARIOS[name] if x_values is None else x_values, "y": ("14.01", "14.00"), "z": ("8.00", "7.99")}
    setups = []
    for axis_no, (axis, pair) in enumerate(values.items()):
        for repeat, value in enumerate(pair):
            sid = f"{name}-{axis}-{repeat + 1}"
            image = save(
                root,
                f"{name}/placements/{sid}.png",
                setup_image(run_no, axis_no, repeat),
            )
            setups.append({"setup_id": sid, "placement": image})
            capture["readings"].append(
                {
                    "axis": axis,
                    "setup_id": sid,
                    "reading_id": f"reading-{sid}",
                    "value": value,
                    "unit": "mm",
                }
            )
    return save(
        root,
        f"{name}/acquisition.json",
        {
            "schema": "simtrail.dimensional-acquisition/1",
            "registration_sha256": pin,
            "lot_id": SPECIMEN["lot_id"],
            "operator_id": "simulated-operator",
            "recorded_at": when,
            "method": "operator_worksheet",
            "capture": capture,
            "setups": setups,
        },
    )


def build(root):
    for side in ("left", "right"):
        mesh = save(root, f"cad/{side}.stl", step_block(side))
        design = {**mesh, "unit": "mm", "axis_scale": dict.fromkeys("xyz", "1")}
        side_plan = plan_for(design, side=side)
        ref = save(root, f"cad/{side}-plan.json", side_plan)
        command(
            "dimensions",
            "guide",
            "--plan",
            root / ref["ref"],
            "--evidence-root",
            root,
            "--out",
            root / f"cad/{side}-guide.html",
        )
        if side == "left":
            plan = side_plan
    evidence = materials(root, plan)
    results = {}
    stage = root / "stage.json"
    for run_no, name in enumerate(SCENARIOS):
        folder = root / name
        reg = {
            "schema": "simtrail.dimensional-registration/1",
            "run_id": f"synthetic-{name}",
            **SPECIMEN,
            **evidence,
            "plan": plan,
        }
        if name == "pending":
            reg.update(
                plan=plan_for(plan["cad"], pending=True), tolerance_approval=None
            )
        link = save(root, f"{name}/registration.json", reg)
        registration = root / link["ref"]
        common = (
            "--registration",
            registration,
            "--expect-registration-sha256",
            link["sha256"],
        )
        if name == "before":
            command(
                "dimensions",
                "station-plan",
                *common,
                "--stage",
                "dimensional-receipt",
                "--out",
                stage,
            )
            command("dimensions", "sheet", *common, "--out", root / "worksheet.html")
        acquired = acquire(root, name, run_no, reg, link["sha256"])
        args = (*common, "--evidence-root", root, "--acquisition", acquired["ref"])
        index_ref = f"{name}/index.json"
        command(
            "dimensions",
            "evaluate",
            *args,
            "--index-out",
            root / index_ref,
            "--out",
            folder / "report.json",
        )
        pin = hashlib.sha256((root / index_ref).read_bytes()).hexdigest()
        replay = command(
            "dimensions",
            "replay",
            index_ref,
            "--evidence-root",
            root,
            "--expect-index-sha256",
            pin,
            "--expect-registration-sha256",
            link["sha256"],
        )
        if replay != json.loads((folder / "report.json").read_bytes()):
            raise ValueError(f"{name}: replay diverged from initial evaluation")
        x = replay["axes"][0]
        results[name] = {
            "status": replay["status"],
            "physical_status": replay["physical_status"],
            "x_reason": x["reason"],
            "index_sha256": pin,
        }
        if name in ("before", "after"):
            capture = folder / "station-capture.json"
            command(
                "dimensions",
                "receive",
                *args,
                "--station-plan",
                stage,
                "--out",
                capture,
            )
            ledger = (
                "--plan",
                stage,
                "--evidence-root",
                root,
                "--db",
                root / "ledger.sqlite3",
            )
            if name == "before":
                entry = command("intake", "run", capture, *ledger, accepted=(1,))
            else:
                entry = command(
                    "intake",
                    "retest",
                    capture,
                    *ledger,
                    "--against",
                    results["before"]["record_id"],
                    "--action",
                    "Fictional rework removed excess material from the X end face.",
                )
            results[name]["record_id"] = entry["record_id"]
            save(root, f"{name}/ledger-entry.json", entry)
    save(root, "results.json", results)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="New demo directory")
    out = parser.parse_args().out.absolute()
    if out.exists() or out.is_symlink():
        parser.error("Choose a new output directory.")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        folder = Path(temp) / "dataset"
        folder.mkdir()
        results = build(folder)
        folder.rename(out)
    for name, result in results.items():
        print(f"{name:9s} {result['status']:13s} X: {result['x_reason']}")
    print(
        f"Physical status: INCONCLUSIVE (all synthetic).\nWorksheet: {out / 'worksheet.html'}"
    )
    print(f"Results and replay hashes: {out / 'results.json'}")


if __name__ == "__main__":
    main()
