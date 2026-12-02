"""Reproduce three static weighing receipts with a fictional display stand on four scales."""

import argparse
import csv
import hashlib
import io
import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from simtrail import weighing_evidence
from simtrail.quality_video import _png
from simtrail.weighing_report import Page, render, worksheet

SITES = {
    "sw": (-32000, -26000),
    "se": (28000, -26000),
    "ne": (28000, 34000),
    "nw": (-32000, 34000),
}
FOOT = [[-20000, -19000], [20000, -19000], [20000, 21000], [-20000, 21000]]
IDS = {
    "centered": "d0e2ce85-2557-46be-9769-0cb9201104c8",
    "offset": "33bb863f-32dd-4ad3-9fb9-a2ccb9391889",
    "incomplete": "7a30c9eb-bedc-452c-bfd3-7cd0d7795cac",
}
COMMON = {
    "source": "synthetic",
    "model": "fictional-display-stand",
    "profile": "stationary-display",
    "configuration": "four-point-bench",
    "hardware_revision": "example-frame-1",
    "firmware": "fixture-simulation-1",
    "fixture_id": "rigid-test-platen",
    "fixture_revision": "1",
    "frame_id": "platen-xy",
    "pose_id": "upright",
    "payload_id": "internal-display-mass",
    "battery_id": "simulated-insert",
}


def save(root, ref, raw):
    path = root / ref
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return {"ref": ref, "sha256": hashlib.sha256(raw).hexdigest()}


def document(root, ref, obj):
    return save(
        root,
        ref,
        (
            json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        ).encode(),
    )


def csv_file(root, ref, fields, rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return save(root, ref, output.getvalue().encode())


def picture(name, ordinal):
    # Synthetic placement view with a translated camera and visible ballast mark.
    side = 54
    pixels = bytearray([232]) * (side * side)
    dx = ordinal * 2 + {"centered": 0, "offset": 1, "incomplete": -1}[name]
    for y in range(9, 44):
        for x in range(7 + dx, 42 + dx):
            if x in (7 + dx, 41 + dx) or y in (9, 43):
                pixels[y * side + x] = 90
    bx = (33 if name == "offset" else 23) + dx
    for y in range(22, 29):
        for x in range(bx - 3, bx + 4):
            pixels[y * side + x] = 70
    for x, y in ((5 + dx, 8), (43 + dx, 8), (5 + dx, 44), (43 + dx, 44)):
        for dy in range(3):
            pixels[(y + dy) * side + x : (y + dy) * side + x + 3] = b"\x21" * 3
    return _png(side, side, pixels)


def synthetic_inputs(root, name):
    """Create the registered virtual setup and its original simulated readings."""
    root.mkdir()
    reg = {
        "schema": "simtrail.weighing-registration/1",
        **COMMON,
        "unit_id": "display-offset" if name == "offset" else "display-center",
        "run_id": "synthetic-" + name,
        "min_setups": 2,
        "max_phase_span_ns": 1_000_000,
        "instruments": {k: "virtual-scale-" + k for k in SITES},
        "supports": [
            {
                "id": k,
                "x_um": x,
                "y_um": y,
                "xy_error_um": 200,
                "net_error_mg": 1200,
                "zero_limit_mg": 1000,
            }
            for k, (x, y) in SITES.items()
        ],
        "criteria": {
            "mass_mg": {"use": "required", "lower": 700000, "upper": 740000},
            "margin_um": {"use": "required", "lower": 10000, "upper": None},
        },
        "qualification": None,
    }

    def note(ref, text):
        return save(root, "evidence/" + ref + ".txt", (text + "\n").encode())

    method = note(
        "contact-method",
        "Simulation reads four perimeter vertices of the separate ground-contact rectangle in platen-xy.",
    )
    qual = {
        "schema": "simtrail.weighing-qualification/1",
        "method_policy_sha256": weighing_evidence.method_policy_digest(reg),
        "approved_by": "fixture-author",
        "coordinates": note(
            "coordinate-record",
            "Simulated platen-xy scale coordinates (um): " + json.dumps(SITES),
        ),
        "calibrations": {
            k: {
                "instrument_id": reg["instruments"][k],
                "valid_from": "2026-01-01T00:00:00Z",
                "valid_until": "2026-12-31T00:00:00Z",
                "certificate": note(
                    "cal-" + k,
                    "Fictional scale "
                    + k
                    + " calibration, net load uncertainty 1200 mg; zero recheck limit 1000 mg.",
                ),
            }
            for k in SITES
        },
        "criteria": {
            k: note(
                "rule-" + k, "Software example criterion " + k + ": " + json.dumps(v)
            )
            for k, v in reg["criteria"].items()
        },
        "footprint_method": method,
    }
    reg["qualification"] = document(root, "qualification.json", qual)
    pinned = document(root, "registration.json", reg)
    captured = IDS[name]
    records = []
    settings = []
    for ordinal in (1, 2):
        pos = f"seat-{ordinal}"
        context = {
            "registration_sha256": pinned["sha256"],
            "acquisition_id": captured,
            "setup_id": pos,
            **{
                k: reg[k]
                for k in (
                    "unit_id",
                    "run_id",
                    "frame_id",
                    "pose_id",
                    "payload_id",
                    "battery_id",
                )
            },
        }
        simulated = {
            "rigid_platform": "fixture platen identified",
            "level": "both fixture tilt axes zero",
            "static": "settled stand in fixed pose",
            "no_external_load": "all external restraints removed",
        }
        checks = {
            k: {
                "observed": True,
                "artifact": note(
                    pos + "-" + k, f"Simulated {context['run_id']} {pos}: {fact}."
                ),
            }
            for k, fact in simulated.items()
        }
        conditions = document(
            root,
            f"{pos}/conditions.json",
            {"schema": "simtrail.weighing-conditions/1", **context, "checks": checks},
        )
        vertices = csv_file(
            root,
            f"{pos}/contact.csv",
            ["acquisition_id", "setup_id", "x_um", "y_um"],
            [
                {"acquisition_id": captured, "setup_id": pos, "x_um": x, "y_um": y}
                for x, y in FOOT
            ],
        )
        footprint = document(
            root,
            f"{pos}/footprint.json",
            {
                "schema": "simtrail.weighing-footprint/1",
                **context,
                "kind": "measured",
                "method": "simulated ground-contact vertex extraction",
                "method_sha256": method["sha256"],
                "vertices_um": FOOT,
                "vertex_error_um": 300,
                "artifact": vertices,
            },
        )
        settings.append(
            {
                "setup_id": pos,
                "placement": save(root, f"{pos}/placement.png", picture(name, ordinal)),
                "conditions": conditions,
                "footprint": footprint,
            }
        )
        loads = [90000, 270000, 270000, 90000] if name == "offset" else [180000] * 4
        if ordinal == 2:
            loads = [v + d for v, d in zip(loads, (200, -200, 300, -300))]
        for phase, n in enumerate(("tare", "loaded", "zero_after")):
            for i, sid in enumerate(SITES):
                if (
                    name == "incomplete"
                    and ordinal == 2
                    and n == "zero_after"
                    and sid == "nw"
                ):
                    continue
                tare = (7000, 11000, 9000, 6000)[i] + ordinal * 100
                value = {
                    "tare": tare,
                    "loaded": tare + loads[i],
                    "zero_after": tare + (i - 1) * 100,
                }[n]
                records.append(
                    {
                        "acquisition_id": captured,
                        "run_id": reg["run_id"],
                        "unit_id": reg["unit_id"],
                        "setup_id": pos,
                        "phase": n,
                        "support_id": sid,
                        "instrument_id": reg["instruments"][sid],
                        "t_ns": ordinal * 20_000_000 + phase * 4_000_000 + i * 20000,
                        "value": format(Decimal(value).scaleb(-3), "f"),
                        "unit": "g",
                    }
                )
    return reg, pinned, captured, records, settings


def submit(root, name):
    reg, pinned, captured, records, settings = synthetic_inputs(root, name)
    raw = csv_file(root, "instrument.csv", list(records[0]), records)
    acq = document(
        root,
        "acquisition.json",
        {
            "schema": "simtrail.weighing-acquisition/1",
            "registration_sha256": pinned["sha256"],
            "acquisition_id": captured,
            **{k: reg[k] for k in (*COMMON, "unit_id", "run_id")},
            "recorded_at": "2026-02-04T10:00:00Z",
            "operator_id": "scripted-operator",
            "format": "csv",
            "raw": raw,
            "setups": settings,
        },
    )
    index, report = weighing_evidence.build_weighing(
        "registration.json",
        acq["ref"],
        expected_registration_sha256=pinned["sha256"],
        evidence_root=root,
        run_id=reg["run_id"],
    )
    frozen = document(root, "index.json", index)
    replay = weighing_evidence.replay_weighing(
        "index.json",
        expected_index_sha256=frozen["sha256"],
        expected_registration_sha256=pinned["sha256"],
        evidence_root=root,
    )
    if replay != report:
        raise ValueError(
            "The indexed setup readings did not replay to the same result."
        )
    document(root, "report.json", report)
    for language in ("zh", "en"):
        (root / f"report.{language}.html").write_text(
            render(report, language=language), encoding="utf-8"
        )
        (root / f"worksheet.{language}.html").write_text(
            worksheet((root / "registration.json").read_bytes(), language=language),
            encoding="utf-8",
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New or empty output directory.")
    dest = parser.parse_args().directory.resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        parser.error("Choose a new or empty output directory.")
    with TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp) / "fixture"
        out.mkdir()
        reports = {name: submit(out / name, name) for name in IDS}
        summary = {name: report["status"] for name, report in reports.items()}
        document(out, "summary.json", summary)
        (out / "example.html").write_text(comparison(reports), encoding="utf-8")
        out.replace(dest)
    print(json.dumps(summary, indent=2))


def comparison(reports):
    from html import escape
    from string import Template

    labels = {
        "centered": "居中 / Centered",
        "offset": "偏载 / Offset",
        "incomplete": "缺复零 / Missing zero",
    }
    rows = []
    diagrams = []
    page = Page("zh")

    def metric(v):
        if v is None:
            return "—"
        return format(Decimal(str(v)).scaleb(-3), ".3f").rstrip("0").rstrip(".") or "0"

    for name, record in reports.items():
        for i, setup in enumerate(record["setups"], 1):
            r = setup["report"]
            p = r["projection"]
            m = r["mass"]
            rows.append(
                f"<tr><th>{labels[name]}</th><td>{i}</td><td>{metric(m['value_mg'])}</td><td>{metric(p['x_um'])}, {metric(p['y_um'])}</td><td>{escape(r['status'])}</td><td>{escape(record['status'])}</td></tr>"
            )
            if i == 1 and name in ("centered", "offset"):
                foot = r["footprint"]
                lo, hi = foot["margin_interval_um"]
                diagrams.append(
                    f"<div><h3>{labels[name]}</h3>"
                    + page.plot(r["supports"], p, foot)
                    + f"<p>独立足底边界余量 {metric(lo)} … {metric(hi)} mm</p></div>"
                )
    return Template(
        Path(__file__).with_name("example-template.html").read_text("utf-8")
    ).substitute(rows="".join(rows), diagrams="".join(diagrams))


if __name__ == "__main__":
    main()
