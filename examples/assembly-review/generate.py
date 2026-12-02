"""Build a synthetic two-station assembly, then replay its changing inspection history."""

import argparse
import copy
import hashlib
import json
import runpy
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from simtrail import dossier, dossier_snapshot, quality
from simtrail.dossier_cli import station_paths
from simtrail.dossier_report import render
from simtrail.intake_store import save

EXAMPLES = Path(__file__).resolve().parent.parent
# Reuse the original public examples' binary STL, placement-image and protocol
# encoders. The servo fixture constructs bytes in memory and opens no serial port.
DIM = runpy.run_path(str(EXAMPLES / "dimensional" / "generate.py"))
SERVO = runpy.run_path(str(EXAMPLES / "servo-receipt" / "generate.py"))
write = DIM["save"]
command = DIM["command"]
UNIT = DIM["SPECIMEN"]["unit_id"]
REVISION = "example-r1"
STATIONS = {
    "geometry": {"ledger": "ledger.sqlite", "evidence_root": "geometry"},
    "actuator": {"ledger": "ledger.sqlite", "evidence_root": "actuator"},
}


def geometry_station(work):
    root = work / "geometry"
    mesh = write(root, "cad/left.stl", DIM["step_block"]("left"))
    design = {**mesh, "unit": "mm", "axis_scale": dict.fromkeys("xyz", "1")}
    plan = DIM["plan_for"](design)
    fixed = {
        "schema": "simtrail.dimensional-registration/1",
        **DIM["SPECIMEN"],
        **DIM["materials"](root, plan),
        "plan": plan,
    }
    registration = dict(fixed, run_id="geometry-before")
    link = write(root, "before/registration.json", registration)
    command(
        "dimensions",
        "station-plan",
        "--registration",
        root / link["ref"],
        "--expect-registration-sha256",
        link["sha256"],
        "--stage",
        "dimensional-receiving",
        "--out",
        root / "stage.json",
    )
    return fixed


def measure_geometry(work, fixed, name, ordinal, *, parent=None):
    root = work / "geometry"
    reg = dict(fixed, run_id=f"geometry-{name}")
    path = root / name / "registration.json"
    if name != "before":
        write(root, f"{name}/registration.json", reg)
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    readings = ("32.23", "32.26") if name == "relapse" else None
    acquisition = DIM["acquire"](root, name, ordinal, reg, pin, x_values=readings)
    form = root / name / "capture.json"
    command(
        "dimensions",
        "receive",
        "--registration",
        path,
        "--expect-registration-sha256",
        pin,
        "--station-plan",
        root / "stage.json",
        "--acquisition",
        acquisition["ref"],
        "--evidence-root",
        root,
        "--out",
        form,
    )
    notes = {
        "after": "Two fresh placements after synthetic rework of the same labeled block.",
        "relapse": "A later inspection of the same block found its X span outside tolerance again.",
    }
    return save(
        work / "ledger.sqlite",
        json.loads(form.read_bytes()),
        plan=json.loads((root / "stage.json").read_bytes()),
        evidence_root=root,
        against=parent,
        action_note=notes.get(name),
    )


def measure_servo(work, item):
    root = work / "actuator"
    stem = item.tag
    reg = {
        "schema": "simtrail.servo-registration/1",
        "source": "synthetic",
        "profile": "example-shutter-drive",
        "unit_id": UNIT,
        "piece_id": "demo-piece-" + item.tag,
        "lot_id": "fictional-display-lot",
        "part_id": "shutter-drive",
        "side": "drive",
        "hardware_revision": REVISION,
        "fixture_id": "virtual-socket",
        "fixture_revision": "sim-1",
        "run_id": "read-" + item.tag,
        "bus_id": None,
        "expected_model_number": 1200,
    }
    registration = write(root, f"{stem}/registration.json", reg)
    tag = write(root, f"{stem}/tag.png", SERVO["tag_image"](item.tag))
    original = SERVO["trace"](reg, registration["sha256"], tag, item)
    original["recorded_at"] = (
        "2025-01-10T09:55:00Z" if item.simulated == 1200 else "2025-01-10T10:05:00Z"
    )
    trace = write(root, f"{stem}/trace.json", original)
    args = [
        "--registration",
        root / registration["ref"],
        "--expect-registration-sha256",
        registration["sha256"],
    ]
    path = root / stem / "stage.json"
    command(
        "servo",
        "station-plan",
        *args,
        "--stage",
        "isolated-drive-receiving",
        "--out",
        path,
    )
    form = root / stem / "capture.json"
    command(
        "servo",
        "receive",
        *args,
        "--station-plan",
        path,
        "--trace",
        trace["ref"],
        "--evidence-root",
        root,
        "--out",
        form,
    )
    plan = json.loads(path.read_bytes())
    archived = save(
        work / "ledger.sqlite",
        json.loads(form.read_bytes()),
        plan=plan,
        evidence_root=root,
    )
    return reg, plan, archived


def required(station, plan, piece, firmware, title, owner, action):
    check = plan["checks"][0]
    return {
        "id": station,
        "label": title,
        "owner": owner,
        "action": action,
        "stage": plan["stage"],
        "source": "synthetic",
        "scope": "piece",
        "piece_id": piece,
        "pending_reason": None,
        "binding": {
            "station": station,
            "profile": plan["profile"],
            "plan_sha256": quality.plan_digest(plan),
            "check_id": check["id"],
            "firmware": firmware,
            "evidence_unit_id": None,
        },
    }


def copy_station_state(src, dest):
    dest.mkdir()
    for station in STATIONS:
        shutil.copytree(src / station, dest / station)
    with (
        closing(
            sqlite3.connect(
                (src / "ledger.sqlite").resolve().as_uri() + "?mode=ro", uri=True
            )
        ) as original,
        closing(sqlite3.connect(dest / "ledger.sqlite")) as copied,
    ):
        original.backup(copied)


def review(directory, plan):
    write(directory, "plan.json", plan)
    write(directory, "stations.json", STATIONS)
    pin = dossier.plan_digest(plan)
    (directory / "plan.sha256").write_text(pin + "\n", encoding="ascii")
    report = dossier.evaluate(
        plan,
        stations=station_paths(directory / "stations.json"),
        expected_plan_sha256=pin,
    )
    write(directory, "report.json", report)
    (directory / "report.zh.html").write_text(render(report), encoding="utf-8")
    (directory / "report.en.html").write_text(
        render(report, language="en"), encoding="utf-8"
    )
    return report


TITLES = {
    "01-missing": ("缺少尺寸工位记录", "One required station is missing"),
    "02-fault": ("尺寸首次超限", "The first dimensional check fails"),
    "03-repaired": ("同件修后重新测量", "The same piece passes on fresh measurements"),
    "04-relapse": ("后续同件再度超限", "A later fault supersedes the earlier pass"),
    "05-tampered": ("改动原始摆位图", "An original placement image has changed"),
    "06-wrong-model": (
        "替换件型号与登记不符",
        "A different labeled replacement has the wrong model",
    ),
    "07-hardware-required": (
        "实物项目只收到合成记录",
        "Hardware review has only synthetic inputs",
    ),
}


def build(directory, work):
    fixed = geometry_station(work)
    correct, wrong = SERVO["SPECIMENS"][1:3]
    registration, servo_plan, servo_record = measure_servo(work, correct)
    dimensional_plan = json.loads((work / "geometry/stage.json").read_bytes())
    drive_label = "驱动器身份 / Actuator identity"
    drive_owner = "收件人员 / Receiving operator"
    drive_action = "隔离并核对实物标签和型号。 / Check the isolated label and model."
    plan = {
        "schema": "simtrail.dossier-plan/1",
        "model": "Fictional display assembly",
        "configuration": "Bench display with a gauged block and one shutter drive",
        "hardware_revision": REVISION,
        "firmware": {"mode": "not-applicable", "value": None},
        "unit_id": UNIT,
        "requirements": [
            required(
                "geometry",
                dimensional_plan,
                fixed["piece_id"],
                "not-applicable:passive-part",
                "台阶块外形 / Block dimensions",
                "计量员 / Metrology operator",
                "按基准面重新摆位测量。 / Reseat the part and repeat the measurements.",
            ),
            required(
                "actuator",
                servo_plan,
                registration["piece_id"],
                servo_record["capture"]["firmware"],
                drive_label,
                drive_owner,
                drive_action,
            ),
        ],
    }
    reports = {}

    def checkpoint(name, source=work, selected=plan):
        folder = directory / name
        copy_station_state(source, folder)
        reports[name] = review(folder, selected)
        return folder

    checkpoint("01-missing")
    first = measure_geometry(work, fixed, "before", 1)
    checkpoint("02-fault")
    second = measure_geometry(work, fixed, "after", 2, parent=first["record_id"])
    good = checkpoint("03-repaired")
    snapshot = dossier_snapshot.snapshot(
        (good / "plan.json").read_bytes(),
        expected_plan_sha256=dossier.plan_digest(plan),
        stations=station_paths(good / "stations.json"),
        destination=good / "snapshot",
    )
    (good / "snapshot.sha256").write_text(
        snapshot["receipt_sha256"] + "\n", encoding="ascii"
    )

    measure_geometry(work, fixed, "relapse", 3, parent=second["record_id"])
    relapse = checkpoint("04-relapse")
    diff = dossier_snapshot.recheck(
        good / "snapshot",
        expected_receipt_sha256=snapshot["receipt_sha256"],
        stations=station_paths(relapse / "stations.json"),
    )
    write(relapse, "earlier-review-recheck.json", diff)
    if (
        diff["review_comparison"] != "CHANGED"
        or diff["snapshot_integrity"] != "VERIFIED"
    ):
        raise ValueError(
            "Expected a genuine later failure while the earlier review snapshot stays intact."
        )

    tampered = directory / "05-tampered"
    copy_station_state(good, tampered)
    # Edit only this isolated exercise copy. Preserve the healthy snapshot and original.
    target = next((tampered / "geometry/after/placements").glob("*.png"))
    target.write_bytes(target.read_bytes() + b"Synthetic alteration")
    reports[tampered.name] = review(tampered, plan)

    replaced = directory / "06-wrong-model"
    copy_station_state(good, replaced)
    replacement, replacement_plan, mismatch = measure_servo(replaced, wrong)
    revised = copy.deepcopy(plan)
    revised["configuration"] += " with a separately labeled replacement drive"
    revised["requirements"][1] = required(
        "actuator",
        replacement_plan,
        replacement["piece_id"],
        mismatch["capture"]["firmware"],
        drive_label,
        drive_owner,
        drive_action,
    )
    reports[replaced.name] = review(replaced, revised)

    physical = copy.deepcopy(plan)
    for item in physical["requirements"]:
        item["source"] = "hardware"
    checkpoint("07-hardware-required", good, physical)

    summaries = {
        name: {
            "status": rep["status"],
            "physical_status": rep["physical_status"],
            "requirements": {row["id"]: row["status"] for row in rep["requirements"]},
        }
        for name, rep in reports.items()
    }
    if any(row["physical_status"] != "HOLD" for row in summaries.values()):
        raise ValueError(
            "An exercise containing only synthetic measurements cannot support physical acceptance."
        )
    write(directory, "expected.json", summaries)
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "out",
        type=Path,
        help="New directory for the generated station evidence and snapshots.",
    )
    out = parser.parse_args().out.absolute()
    if out.exists() or out.is_symlink():
        parser.error("Choose a new output directory.")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage, work = Path(tmp) / "cases", Path(tmp) / "stations"
        stage.mkdir()
        results = build(stage, work)
        rows = "\n".join(
            f'<li><p>{zh} · {en}</p><a href="{name}/report.zh.html">中文报告</a> · '
            f'<a lang="en" href="{name}/report.en.html">English report</a></li>'
            for name, (zh, en) in TITLES.items()
        )
        (stage / "index.html").write_text(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>装配复核 / Assembly review</title>'
            '<main style="max-width:56rem;margin:2rem auto;font:1.05rem/1.5 system-ui;padding:0 1rem">'
            "<h1>一次修复能管多久？ / Does the repair hold?</h1>"
            "<p>两个工位检查同一台虚构装配。逐步查看尺寸复发、错料和损坏原件怎样改变判断。</p>"
            '<p lang="en">Follow one fictional assembly through two stations. Every measurement is synthetic. '
            "Each report replays the original evidence and a real local SQLite ledger.</p>"
            f"<ol>{rows}</ol></main></html>",
            encoding="utf-8",
        )
        stage.rename(out)
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
