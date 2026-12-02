"""Prepare a static weighing station and replay its local readings and installation evidence."""

import csv
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import quality, weighing
from . import weighing_evidence as evidence
from .inspection import _aware_time
from .intake import parse_input, read_input
from .local_receipt import link_file, save_index
from .reader_cli import _json, _write_new


def configure(parser):
    subs = parser.add_subparsers(dest="action", required=True)
    draft = subs.add_parser(
        "draft",
        help="Create a method draft with unknown geometry and acceptance limits.",
    )
    for k in ("model", "profile", "hardware-revision", "configuration"):
        draft.add_argument("--" + k, required=True)
    draft.add_argument("--source", choices=("hardware", "synthetic"), required=True)
    draft.add_argument("--min-setups", type=int, required=True)
    register = subs.add_parser(
        "register", help="Bind the reviewed method to the actual unit and run."
    )
    register.add_argument("--draft", required=True, type=Path)
    for k in ("unit-id", "run-id", "firmware"):
        register.add_argument("--" + k, required=True)
    register.add_argument(
        "--qualification", help="Relative path to the approved weighing qualification."
    )
    sheet = subs.add_parser(
        "worksheet", help="Render the repeat-placement field worksheet as offline HTML."
    )
    sheet.add_argument("--language", choices=("zh", "en"), default="zh")
    form = subs.add_parser(
        "prepare",
        help="Prepare one acquisition with an offline entry page, CSV rows and worksheet JSON.",
    )
    form.add_argument("--language", choices=("zh", "en"), default="zh")
    record = subs.add_parser(
        "record",
        help="Index the returned readings and setup artifacts without changing the originals.",
    )
    choice = record.add_mutually_exclusive_group(required=True)
    choice.add_argument(
        "--form",
        type=Path,
        help="Prepared worksheet referring to original CSV or JSON readings.",
    )
    choice.add_argument(
        "--entry",
        help="Browser-exported operator entry, relative to the evidence root.",
    )
    record.add_argument(
        "--prepared-form",
        metavar="REF",
        help="With --entry, pin the independently retained blank worksheet relative to the evidence root.",
    )
    imp = subs.add_parser(
        "import-csv",
        help="Import an instrument CSV using an explicit mapping and retain its original evidence.",
    )
    imp.add_argument("--source-csv", required=True)
    imp.add_argument("--mapping", required=True)
    imp.add_argument("--form", required=True, type=Path)

    cond = subs.add_parser(
        "conditions",
        help="Bind actual setup condition observations to their local originals.",
    )
    cond.add_argument(
        "--observe",
        nargs=3,
        action="append",
        default=[],
        metavar=("CONDITION", "true|false", "ARTIFACT_REF"),
    )
    footprint = subs.add_parser(
        "footprint",
        help="Bind the measured or design contact coordinates to a distinct placement.",
    )
    footprint.add_argument(
        "--kind", choices=("measured", "cad-reference"), required=True
    )
    footprint.add_argument(
        "--vertices-ref",
        required=True,
        help="Original convex perimeter coordinates, in the registered frame.",
    )
    footprint.add_argument("--method", required=True)
    footprint.add_argument(
        "--method-ref", help="Relative path to the approved footprint method."
    )
    footprint.add_argument("--vertex-error-um", type=int)
    for sub in (cond, footprint):
        sub.add_argument("--form", type=Path, required=True)
        sub.add_argument("--setup", required=True)
    assess = subs.add_parser(
        "evaluate", help="Recalculate the static result and list missing evidence."
    )
    assess.add_argument(
        "--acquisition", help="Relative acquisition path; omit for an empty baseline."
    )
    assess.add_argument("--index-out", type=Path)
    stage = subs.add_parser(
        "station-plan", help="Bind selected static criteria to the inspection ledger."
    )
    stage.add_argument("--stage", default="static-weighing")
    stage.add_argument("--criterion", action="append", choices=weighing.METRICS)
    receive = subs.add_parser(
        "receive",
        help="Prepare a unit inspection capture referencing one weighing acquisition.",
    )
    receive.add_argument("--station-plan", required=True, type=Path)
    receive.add_argument("--acquisition", required=True)
    replay = subs.add_parser(
        "replay",
        help="Reopen the registered originals and recompute the indexed inspection.",
    )
    replay.add_argument("index_ref")
    replay.add_argument("--expect-index-sha256", required=True)
    replay.add_argument("--expect-registration-sha256")
    for sub in (sheet, form, record, assess, stage, receive, cond, footprint, imp):
        sub.add_argument("--registration", required=True, type=Path)
        sub.add_argument(
            "--expect-registration-sha256",
            required=sub in (form, record, cond, footprint, imp),
        )
    for sub in (register, form, record, assess, receive, replay, cond, footprint, imp):
        sub.add_argument("--evidence-root", required=True, type=Path)
    for sub in (
        draft,
        register,
        sheet,
        form,
        record,
        stage,
        receive,
        cond,
        footprint,
        imp,
    ):
        sub.add_argument("--out", type=Path, required=True)
    for sub in (assess, replay):
        sub.add_argument("--format", choices=("json", "html"), default="json")
        sub.add_argument("--language", choices=("zh", "en"), default="zh")
        sub.add_argument("--out", type=Path)


def _prepare(reg, pin, root, out, *, language):
    if not reg["supports"] or any(
        reg[k] is None
        for k in (
            "unit_id",
            "run_id",
            "frame_id",
            "fixture_id",
            "fixture_revision",
            "firmware",
        )
    ):
        raise ValueError(
            "Identify the unit, run, firmware, fixture, frame and scale positions before preparing acquisition."
        )
    ref = out.parent.resolve(strict=True).relative_to(root) / out.name / "readings.csv"
    capture_id = str(uuid4())
    form = {
        "schema": "simtrail.weighing-worksheet/1",
        "registration_sha256": pin,
        "acquisition_id": capture_id,
        "operator_id": None,
        "recorded_at": None,
        "recording_method": None,
        "format": "csv",
        "raw_ref": ref.as_posix(),
        "setups": [
            {
                "setup_id": f"placement-{n}",
                "placement_ref": None,
                "conditions_ref": None,
                "footprint_ref": None,
            }
            for n in range(1, reg["min_setups"] + 1)
        ],
    }
    with TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp) / "capture"
        folder.mkdir(mode=0o700)
        (folder / "worksheet.json").write_text(_json(form), encoding="utf-8")
        from .weighing_entry import render

        (folder / "entry.html").write_text(
            render(reg, form, language=language), encoding="utf-8"
        )

        with (folder / "readings.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f, fieldnames=evidence.csv_header(), lineterminator="\n"
            )
            writer.writeheader()
            for setup in form["setups"]:
                for phase in ("tare", "loaded", "zero_after"):
                    for support in reg["supports"]:
                        writer.writerow(
                            {
                                "acquisition_id": capture_id,
                                "run_id": reg["run_id"],
                                "unit_id": reg["unit_id"],
                                "setup_id": setup["setup_id"],
                                "phase": phase,
                                "support_id": support["id"],
                            }
                        )
        _publish_dir(folder, out)


def _publish_dir(folder, out):
    if os.name == "nt":
        folder.rename(out)
    else:
        out.mkdir(mode=0o700)
        try:
            os.replace(folder, out)
        except OSError:
            out.rmdir()
            raise


def _record(reg, pin, root, form, *, raw_link=None):
    fields = {
        "schema",
        "registration_sha256",
        "acquisition_id",
        "operator_id",
        "recorded_at",
        "recording_method",
        "format",
        "raw_ref",
        "setups",
    }
    if (
        not isinstance(form, dict)
        or set(form) != fields
        or form["schema"] != "simtrail.weighing-worksheet/1"
        or form["registration_sha256"] != pin
    ):
        raise ValueError("Select a measurement worksheet for this exact registration.")
    if (
        not isinstance(form["operator_id"], str)
        or not form["operator_id"].strip()
        or not _aware_time(form["recorded_at"])
        or form["format"] not in ("csv", "json")
        or form["recording_method"]
        not in ("operator_transcription", "instrument_export")
        or not isinstance(form["setups"], list)
        or len(form["setups"]) > 32
    ):
        raise ValueError(
            "Identify this acquisition, operator, reading method and setup rows."
        )
    from uuid import UUID

    if (
        not isinstance(form["acquisition_id"], str)
        or str(UUID(form["acquisition_id"])) != form["acquisition_id"]
        or UUID(form["acquisition_id"]).version != 4
    ):
        raise ValueError("Use the generated acquisition identifier.")
    cues = []
    seen = set()
    for row in form["setups"]:
        if (
            not isinstance(row, dict)
            or set(row)
            != {"setup_id", "placement_ref", "conditions_ref", "footprint_ref"}
            or not isinstance(row["setup_id"], str)
            or not row["setup_id"].strip()
            or row["setup_id"].casefold() in seen
        ):
            raise ValueError(
                "Use unique placement identifiers and their relative evidence references."
            )
        seen.add(row["setup_id"].casefold())
        cues.append(
            {
                "setup_id": row["setup_id"],
                **{
                    k: link_file(root, row[k + "_ref"])
                    if row[k + "_ref"] is not None
                    else None
                    for k in ("placement", "conditions", "footprint")
                },
            }
        )
    return {
        "schema": evidence.ACQUISITION_SCHEMA,
        **{k: reg[k] for k in (*weighing.IDENTITY, *evidence.STATE)},
        **{
            k: form[k]
            for k in (
                "acquisition_id",
                "registration_sha256",
                "operator_id",
                "recorded_at",
                "format",
                "recording_method",
            )
        },
        "raw": raw_link if raw_link is not None else link_file(root, form["raw_ref"]),
        "setups": cues,
    }


def _out(args, report):
    from .weighing_report import render

    _write_new(
        args.out,
        render(report, language=args.language)
        if args.format == "html"
        else _json(report),
    )


def execute(args):
    if args.out is not None and (args.out.exists() or args.out.is_symlink()):
        raise ValueError("Choose a new output path.")
    if args.action == "draft":
        reg = {
            "schema": weighing.REGISTRATION,
            **{k: getattr(args, k, None) for k in weighing.IDENTITY},
            **dict.fromkeys(evidence.STATE),
            "min_setups": args.min_setups,
            "supports": [],
            "max_phase_span_ns": None,
            "instruments": {},
            "qualification": None,
            "criteria": {
                metric: {
                    "use": "required" if metric == "mass_mg" else "reference",
                    "lower": None,
                    "upper": None,
                }
                for metric in weighing.METRICS
            },
        }
        evidence.validate_registration(reg)
        _write_new(args.out, _json(reg))
        return 0
    if args.action == "register":
        reg = read_input(args.draft)
        evidence.validate_registration(reg)
        for k, v in (
            ("unit_id", args.unit_id),
            ("run_id", args.run_id),
            ("firmware", args.firmware),
        ):
            if reg[k] not in (None, v):
                raise ValueError(f"Draft has a different {k}.")
            reg[k] = v
        if args.qualification:
            link = link_file(args.evidence_root, args.qualification)
            if reg["qualification"] not in (None, link):
                raise ValueError("Registration has a different qualification.")
            reg["qualification"] = link
        policy = evidence.station_policy_digest(reg)
        raw = _json(reg)
        _write_new(args.out, raw)
        print(
            _json(
                {
                    "registration_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                    "station_policy_sha256": policy,
                }
            )
        )
        return 0
    if args.action == "replay":
        _out(
            args,
            evidence.replay_weighing(
                args.index_ref,
                expected_index_sha256=args.expect_index_sha256,
                expected_registration_sha256=args.expect_registration_sha256,
                evidence_root=args.evidence_root,
            ),
        )
        return 0
    with args.registration.open("rb") as f:
        raw = f.read(2_000_001)
    reg = evidence.validate_registration(parse_input(raw))
    pin = hashlib.sha256(raw).hexdigest()
    if (
        args.expect_registration_sha256 is not None
        and args.expect_registration_sha256 != pin
    ):
        raise ValueError("Weighing registration digest differs.")
    if args.action == "worksheet":
        from .weighing_report import worksheet

        _write_new(args.out, worksheet(raw, language=args.language))
        return 0
    if args.action == "station-plan":
        selected = (
            args.criterion
            if args.criterion
            else [k for k, v in reg["criteria"].items() if v["use"] == "required"]
        )
        if (
            not selected
            or len(set(selected)) != len(selected)
            or any(
                k not in reg["criteria"] or reg["criteria"][k]["use"] != "required"
                for k in selected
            )
        ):
            raise ValueError(
                "Choose distinct required criteria from the registered method."
            )
        rules = [
            {
                "id": "weigh." + k,
                "kind": "static_weighing",
                "source": reg["source"],
                "label": k,
                "criterion": k,
                "basis": "Frozen method for static weighing in the registered pose, frame and load configuration.",
                "weighing_policy_sha256": evidence.station_policy_digest(reg),
            }
            for k in selected
        ]
        stage = {
            "schema": quality.PLAN_SCHEMA,
            "stage": args.stage,
            "checks": rules,
            **{
                k: reg[k]
                for k in (
                    "profile",
                    "hardware_revision",
                    "fixture_id",
                    "fixture_revision",
                )
            },
        }
        _write_new(args.out, _json(quality.validate_plan(stage)))
        return 0
    root = args.evidence_root.resolve(strict=True)
    if args.action in ("conditions", "footprint"):
        form = read_input(args.form)
        setups = form.get("setups") if isinstance(form, dict) else None
        if (
            not isinstance(setups, list)
            or form.get("schema") != "simtrail.weighing-worksheet/1"
            or form.get("registration_sha256") != pin
            or sum(
                isinstance(row, dict) and row.get("setup_id") == args.setup
                for row in setups
            )
            != 1
        ):
            raise ValueError(
                "Select one expected placement in this registered acquisition worksheet."
            )
        ctx = evidence.setup_binding(reg, pin, form, args.setup)
        if args.action == "conditions":
            checks = {}
            for key, value, ref in args.observe:
                if (
                    key not in evidence.CONDITIONS
                    or key in checks
                    or value not in ("true", "false")
                ):
                    raise ValueError(
                        "Use each supported condition once, with true or false and its evidence file."
                    )
                checks[key] = {
                    "observed": value == "true",
                    "artifact": link_file(root, ref),
                }
            obj = {"schema": "simtrail.weighing-conditions/1", **ctx, "checks": checks}
        else:
            from .reader_batch_evidence import _read

            if args.vertex_error_um is not None and args.vertex_error_um < 0:
                raise ValueError("Footprint error bound must be nonnegative.")
            ref, data = _read(root, args.vertices_ref)
            vertices = evidence.decode_vertices(data, ref, ctx)
            obj = {
                "schema": "simtrail.weighing-footprint/1",
                **ctx,
                "method": args.method,
                "kind": args.kind,
                "vertices_um": vertices,
                "vertex_error_um": args.vertex_error_um,
                "artifact": ref,
            }
            if args.method_ref:
                obj["method_sha256"] = link_file(root, args.method_ref)["sha256"]
        _write_new(args.out, _json(obj))
        return 0
    if args.action == "prepare":
        _prepare(reg, pin, root, args.out, language=args.language)
        return 0
    if args.action == "import-csv":
        from .weighing_import import canonical_bytes, import_csv

        form = read_input(args.form)
        if (
            not isinstance(form, dict)
            or form.get("schema") != "simtrail.weighing-worksheet/1"
            or form.get("registration_sha256") != pin
            or not isinstance(form.get("acquisition_id"), str)
            or not isinstance(form.get("setups"), list)
        ):
            raise ValueError("Select the worksheet for this registration.")
        if not all(
            isinstance(s, dict) and isinstance(s.get("setup_id"), str)
            for s in form["setups"]
        ):
            raise ValueError("Expected identified setup rows.")
        dest = args.out.absolute()
        folder_ref = dest.parent.resolve(strict=True).relative_to(root) / dest.name
        mapped = import_csv(
            args.source_csv,
            args.mapping,
            evidence_root=root,
            registration=reg,
            acquisition_id=form["acquisition_id"],
            setup_ids=[s["setup_id"] for s in form["setups"]],
        )
        raw = canonical_bytes(mapped["rows"])
        link = {
            "ref": (folder_ref / "readings.json").as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
        if link["sha256"] != mapped["canonical_sha256"]:
            raise ValueError("Imported output digest differs.")
        acquisition = _record(
            reg,
            pin,
            root,
            {
                **form,
                "recording_method": "instrument_export",
                "format": "json",
                "raw_ref": link["ref"],
            },
            raw_link=link,
        )
        acquisition["import_provenance"] = mapped["provenance"]
        with TemporaryDirectory(dir=dest.parent) as tmp:
            stage = Path(tmp) / "import"
            stage.mkdir(mode=0o700)
            (stage / "readings.json").write_bytes(raw)
            (stage / "acquisition.json").write_text(
                _json(acquisition), encoding="utf-8"
            )
            (stage / "import-report.json").write_text(
                _json({k: v for k, v in mapped.items() if k != "rows"}),
                encoding="utf-8",
            )
            _publish_dir(stage, dest)
        print(
            _json(
                {
                    "status": mapped["status"],
                    "canonical_sha256": link["sha256"],
                    "acquisition_ref": (folder_ref / "acquisition.json").as_posix(),
                }
            )
        )
        return 0 if mapped["status"] == "MAPPED" else 3
    if args.action == "record":
        if args.entry is not None:
            from .reader_batch_evidence import _read
            from .weighing_entry_data import entry_rows, verify_issued_worksheet

            ref, data = _read(root, args.entry)
            entry = parse_input(data)
            entry_rows(entry, reg, pin=pin)
            acquisition = _record(reg, pin, root, entry["worksheet"], raw_link=ref)
            acquisition["format"] = "entry-json"
            if args.prepared_form is not None:
                issued_ref, issued_raw = _read(root, args.prepared_form)
                verify_issued_worksheet(
                    parse_input(issued_raw),
                    entry["worksheet"],
                    expected_setups=reg["min_setups"],
                )
                acquisition["issued_worksheet"] = issued_ref
        else:
            if args.prepared_form is not None:
                raise ValueError(
                    "--prepared-form applies only to a browser return selected with --entry."
                )
            acquisition = _record(reg, pin, root, read_input(args.form))
        _write_new(args.out, _json(acquisition))
        return 0
    reg_ref = args.registration.resolve(strict=True).relative_to(root).as_posix()
    index, report = evidence.build_weighing(
        reg_ref,
        args.acquisition,
        expected_registration_sha256=pin,
        evidence_root=root,
        run_id=reg["run_id"],
    )
    if args.action == "evaluate":
        if args.index_out:
            args.index_out.resolve().relative_to(root)
            if args.out and args.index_out.resolve() == args.out.resolve():
                raise ValueError("Choose separate index and report files.")
            _write_new(args.index_out, _json(index))
        _out(args, report)
        return 0
    stage = read_input(args.station_plan)
    form = quality.template(stage)
    policy = evidence.station_policy_digest(reg)
    checks = [r for r in stage["checks"] if r["kind"] == "static_weighing"]
    if (
        not checks
        or any(
            r["weighing_policy_sha256"] != policy
            or r["source"] != reg["source"]
            or r["criterion"] not in reg["criteria"]
            or reg["criteria"][r["criterion"]]["use"] != "required"
            for r in checks
        )
        or any(
            stage[k] != reg[k]
            for k in ("profile", "hardware_revision", "fixture_id", "fixture_revision")
        )
    ):
        raise ValueError(
            "Station does not select the registered weighing criteria and configuration."
        )
    if not _aware_time(report.get("recorded_at")):
        raise ValueError("Archive an identified, timestamped acquisition.")
    link = save_index(root, index, prefix="weighing")
    form.update(
        unit_id=reg["unit_id"],
        run_id=reg["run_id"],
        firmware=reg["firmware"],
        recorded_at=report["recorded_at"],
    )
    for rule in checks:
        form["observations"][rule["id"]] = {
            "source": reg["source"],
            "run_id": reg["run_id"],
            "evidence": link,
        }
    _write_new(args.out, _json(form))
    print(_json({"index": link, "status": report["status"]}))
    return 0
