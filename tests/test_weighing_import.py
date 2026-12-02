"""Exercise immutable vendor exports and explicit mappings with a generated station."""

import csv
import hashlib
import io
import json
from decimal import Decimal

import pytest
from test_weighing_evidence import make_station, put
from test_weighing_station import prepare

from simtrail import intake_store, weighing_evidence
from simtrail import weighing_import as imp


def table(headers, records, *, delimiter=";", encoding="utf-8-sig"):
    out = io.StringIO()
    writer = csv.writer(out, delimiter=delimiter, lineterminator="\r\n")
    writer.writerow(headers)
    writer.writerows(records)
    return out.getvalue().encode(encoding)


def vendor(root, reg, cap, wide=False):
    raw = json.loads((root / cap["raw"]["ref"]).read_bytes())
    phases = {"tare": "EMPTY", "loaded": "WEIGH", "zero_after": "RETURN"}
    convert = lambda v: ("+" + format(Decimal(v) / 1000, ".3f").rjust(9, "0")).replace(
        ".", ","
    )
    tick = lambda t: format(Decimal(1000) + Decimal(t) / 1_000_000, "f").replace(
        ".", ","
    )
    fields = {
        "setup_id": {"column": "Pose"},
        "phase": {"column": "Step", "values": {v: k for k, v in phases.items()}},
        "t_ns": {"column": "Timer"},
    }
    if not wide:
        headers = [
            "Pose",
            "Step",
            "Serial",
            "Channel",
            "Amount",
            "Timer",
            "Units",
            "Operator note",
        ]
        records = [
            [
                r["setup_id"],
                phases[r["phase"]],
                r["instrument_id"],
                r["support_id"],
                convert(r["value"]),
                tick(r["t_ns"]),
                "Grams",
                "unused;note",
            ]
            for r in raw
        ]
        channels = [
            {
                "support_id": {"column": "Channel"},
                "instrument_id": {"column": "Serial"},
                "value": {"column": "Amount"},
                "unit": {"column": "Units", "values": {"Grams": "g"}},
            }
        ]
    else:
        ids = list(reg["instruments"])
        headers = [
            "Pose",
            "Step",
            "Timer",
            *(n for k in ids for n in (f"W-{k}", f"T-{k}")),
        ]
        channels = [
            {
                "support_id": {"constant": k},
                "instrument_id": {"constant": reg["instruments"][k]},
                "value": {"column": f"W-{k}"},
                "unit": {"constant": "g"},
                "t_ns": {"column": f"T-{k}"},
            }
            for k in ids
        ]
        records = []
        for sid in ("first", "repeat"):
            for p, phase_token in phases.items():
                by = {
                    r["support_id"]: r
                    for r in raw
                    if r["phase"] == p and r["setup_id"] == sid
                }
                records.append(
                    [
                        sid,
                        phase_token,
                        tick(min(r["t_ns"] for r in by.values())),
                        *(
                            v
                            for k in ids
                            for v in (convert(by[k]["value"]), tick(by[k]["t_ns"]))
                        ),
                    ]
                )
    mapping = {
        "schema": imp.MAP_SCHEMA,
        "delimiter": ";",
        "decimal_mark": ",",
        "time_unit": "ms",
        "time_origin": "1000",
        "fields": fields,
        "channels": channels,
    }
    return headers, records, mapping


def derive(root, reg, cap, headers, records, mapping):
    src = put(root, "files/native.csv", table(headers, records))
    m = put(root, "files/mapping.json", mapping)
    return imp.import_csv(
        src,
        m,
        evidence_root=root,
        registration=reg,
        acquisition_id=cap["acquisition_id"],
        setup_ids=[s["setup_id"] for s in cap["setups"]],
    )


def attach(root, cap, mapped):
    cap.update(
        format="json",
        recording_method="instrument_export",
        import_provenance=mapped["provenance"],
        raw=put(root, "files/derived.json", imp.canonical_bytes(mapped["rows"])),
    )
    return cap


@pytest.mark.parametrize("wide", [False, True])
def test_long_and_wide_exports_reproduce_exact_units_and_timestamps(tmp_path, wide):
    reg, pin, ref = make_station(tmp_path, fmt="json")
    cap = json.loads((tmp_path / ref).read_bytes())
    original = json.loads((tmp_path / cap["raw"]["ref"]).read_bytes())
    result = derive(tmp_path, reg, cap, *vendor(tmp_path, reg, cap, wide))
    assert (
        result["status"] == "MAPPED"
        and result["coverage"]["expected"] == result["coverage"]["matched"] == 24
    )
    assert (
        result["coverage"]["source_records"] == (6 if wide else 24)
        and result["coverage"]["derived_rows"] == 24
    )
    assert [
        (v["t_ns"], Decimal(v["value"]) * 1000, v["instrument_id"])
        for v in result["rows"]
    ] == [(r["t_ns"], int(r["value"]), r["instrument_id"]) for r in original]
    put(tmp_path, ref, attach(tmp_path, cap, result))
    idx, report = weighing_evidence.build_weighing(
        "reg-r1.json",
        ref,
        expected_registration_sha256=pin,
        evidence_root=tmp_path,
        run_id="r1",
    )
    assert (
        report["physical_status"] == "PASS"
        and report["reading_provenance"] == "replayed_csv_export"
    )
    assert report["instrument_source_sha256"] == result["source"]["sha256"]
    index = put(tmp_path, "archive/idx.json", idx)

    def replay():
        return weighing_evidence.replay_weighing(
            index["ref"], expected_index_sha256=index["sha256"], evidence_root=tmp_path
        )

    assert replay() == report
    native = tmp_path / result["source"]["ref"]
    raw = native.read_bytes()
    native.unlink()
    stale = replay()
    assert (
        stale["physical_status"] == "INCONCLUSIVE"
        and stale["evidence_integrity"] == "UNVERIFIED"
    )
    assert stale["reading_provenance"] != "replayed_csv_export"
    native.write_bytes(raw)
    (tmp_path / result["mapping"]["ref"]).write_text("{}")
    assert replay()["status"] == "INCONCLUSIVE"


def test_missing_duplicates_unknowns_and_other_valid_readings_are_all_visible(tmp_path):
    reg, _, ref = make_station(tmp_path, fmt="json")
    cap = json.loads((tmp_path / ref).read_bytes())
    headers, rows, m = vendor(tmp_path, reg, cap)
    rows[1] = rows[0].copy()
    rows[2][3] = "unknown"
    rows[3][1] = "unmapped-step"
    rows[4][4] = ""
    result = derive(tmp_path, reg, cap, headers, rows, m)
    cov = result["coverage"]
    assert (
        result["status"] == "INCONCLUSIVE"
        and cov["expected"] == 24
        and cov["derived_rows"] == 24
    )
    assert (
        len(cov["missing"]) == 3
        and len(cov["duplicates"]) == 1
        and len(cov["incomplete"]) == 1
    )
    assert (
        cov["matched"]
        + len(cov["missing"])
        + len(cov["duplicates"])
        + len(cov["incomplete"])
        == cov["expected"]
    )
    assert {
        "unknown_support",
        "unknown_phase",
        "unmapped_source_value",
        "missing_source_value",
    } <= set(result["issues"])


def test_no_time_never_becomes_a_row_number_or_a_shared_timestamp(tmp_path):
    reg, pin, ref = make_station(tmp_path, fmt="json")
    cap = json.loads((tmp_path / ref).read_bytes())
    h, rows, m = vendor(tmp_path, reg, cap, True)
    for ch in m["channels"]:
        ch.pop("t_ns")
    result = derive(tmp_path, reg, cap, h, rows, m)
    assert result["status"] == "INCONCLUSIVE" and all(
        r["t_ns"] is None for r in result["rows"]
    )
    assert "shared_time_not_corroborated" in result["issues"]
    put(tmp_path, ref, attach(tmp_path, cap, result))
    _, untrusted = weighing_evidence.build_weighing(
        "reg-r1.json",
        ref,
        expected_registration_sha256=pin,
        evidence_root=tmp_path,
        run_id="r1",
    )
    assert (
        untrusted["physical_status"] == "INCONCLUSIVE"
        and untrusted["setups"][0]["report"]["mass"]["value_mg"] == 400000
    )
    m["shared_time_evidence"] = put(
        tmp_path,
        "files/latch-proof.txt",
        b"Fictional test record of a shared synchronized conversion.",
    )
    mapped = derive(tmp_path, reg, cap, h, rows, m)
    assert (
        mapped["status"] == "MAPPED"
        and mapped["shared_time_evidence"]["status"] == "VERIFIED"
    )
    m["fields"]["t_ns"] = None
    assert all(
        r["t_ns"] is None for r in derive(tmp_path, reg, cap, h, rows, m)["rows"]
    )


def test_unsupported_mapping_or_altered_derived_table_cannot_pass(tmp_path):
    reg, pin, ref = make_station(tmp_path, fmt="json")
    cap = json.loads((tmp_path / ref).read_bytes())
    h, rows, m = vendor(tmp_path, reg, cap)
    data = derive(tmp_path, reg, cap, h, rows, m)
    attach(tmp_path, cap, data)
    altered = list(data["rows"])
    altered[0] = {**altered[0], "value": "9.4"}
    cap["raw"] = put(tmp_path, "files/derived.json", imp.canonical_bytes(altered))
    put(tmp_path, ref, cap)
    _, report = weighing_evidence.build_weighing(
        "reg-r1.json",
        ref,
        expected_registration_sha256=pin,
        evidence_root=tmp_path,
        run_id="r1",
    )
    assert (
        report["evidence"]["instrument_import"]["reason"]
        == "derived_readings_differ_from_export"
        and report["status"] == "INCONCLUSIVE"
    )
    m["channels"][0]["value"] = {"constant": "100"}
    with pytest.raises(ValueError):
        derive(tmp_path, reg, cap, h, rows, m)
    m["channels"][0]["value"] = {"column": "Amount"}
    m["channels"].append(dict(m["channels"][0]))
    with pytest.raises(ValueError, match="reading column"):
        derive(tmp_path, reg, cap, h, rows, m)


def test_missing_column_and_unusable_units_keep_denominator(tmp_path):
    reg, _, ref = make_station(tmp_path, fmt="json")
    cap = json.loads((tmp_path / ref).read_bytes())
    h, rows, m = vendor(tmp_path, reg, cap)
    m["channels"][0]["unit"] = {"column": "Not on this model"}
    r = derive(tmp_path, reg, cap, h, rows, m)
    assert r["status"] == "INCONCLUSIVE" and r["coverage"]["matched"] == 0
    assert (
        len(r["rows"])
        == r["coverage"]["expected"]
        == len(r["coverage"]["incomplete"])
        == 24
    )


def test_ledger_rejects_reusing_native_bytes_even_with_new_session_labels(tmp_path):
    db = tmp_path / "station.sqlite"

    def session(name, date):
        root = tmp_path / name

        def edit(cap):
            reg = json.loads((root / f"reg-{name}.json").read_bytes())
            data = derive(root, reg, cap, *vendor(root, reg, cap))
            attach(root, cap, data)

        _, policy, body = prepare(root, name, edit=edit, fmt="json", recorded_at=date)
        return root, policy, body

    root, p, cap = session("first-run", "2026-01-01T00:00:00Z")
    initial = intake_store.save(db, cap, plan=p, evidence_root=root)
    root2, p2, cap2 = session("second-run", "2026-01-02T00:00:00Z")
    assert (root / "files/native.csv").read_bytes() == (
        root2 / "files/native.csv"
    ).read_bytes()
    assert (
        hashlib.sha256((root / "files/derived.json").read_bytes()).digest()
        != hashlib.sha256((root2 / "files/derived.json").read_bytes()).digest()
    )
    with pytest.raises(ValueError, match="fresh readings|reuse"):
        intake_store.save(
            db, cap2, plan=p2, evidence_root=root2, against=initial["record_id"]
        )


def test_vendor_mapping_cannot_read_an_absolute_or_escaping_source(tmp_path):
    root = tmp_path / "bundle"
    reg, _, ref = make_station(root, fmt="json")
    cap = json.loads((root / ref).read_bytes())
    h, rows, m = vendor(root, reg, cap)
    info = derive(root, reg, cap, h, rows, m)
    src = root / info["source"]["ref"]
    other = tmp_path / "outside"
    src.rename(other)
    src.symlink_to(other)
    with pytest.raises(ValueError, match="verify"):
        imp.import_csv(
            info["source"],
            info["mapping"],
            evidence_root=root,
            registration=reg,
            acquisition_id=cap["acquisition_id"],
            setup_ids=["first", "repeat"],
        )


def test_old_instrument_method_label_keeps_its_existing_semantics(tmp_path):
    _, pin, ref = make_station(tmp_path, fmt="json")
    cap = json.loads((tmp_path / ref).read_bytes())
    cap["recording_method"] = "instrument_export"
    put(tmp_path, ref, cap)
    _, report = weighing_evidence.build_weighing(
        "reg-r1.json",
        ref,
        expected_registration_sha256=pin,
        evidence_root=tmp_path,
        run_id="r1",
    )
    assert (
        report["status"] == "PASS"
        and report["reading_provenance"] == "pinned_reading_file"
    )
    assert (
        "instrument_source_sha256" not in report
        and "instrument_import" not in report["evidence"]
    )


def test_shared_wide_clock_cannot_survive_loss_of_its_original_latch_evidence(tmp_path):
    reg, pin, ref = make_station(tmp_path, fmt="json")
    cap = json.loads((tmp_path / ref).read_bytes())
    h, rows, m = vendor(tmp_path, reg, cap, True)
    for c in m["channels"]:
        del c["t_ns"]
    m["shared_time_evidence"] = put(
        tmp_path, "files/latch.txt", b"Fictional documented common sample clock."
    )
    data = derive(tmp_path, reg, cap, h, rows, m)
    put(tmp_path, ref, attach(tmp_path, cap, data))
    idx, r = weighing_evidence.build_weighing(
        "reg-r1.json",
        ref,
        expected_registration_sha256=pin,
        evidence_root=tmp_path,
        run_id="r1",
    )
    assert r["status"] == "PASS"
    link = put(tmp_path, "archive/idx.json", idx)
    (tmp_path / m["shared_time_evidence"]["ref"]).unlink()
    stale = weighing_evidence.replay_weighing(
        link["ref"], expected_index_sha256=link["sha256"], evidence_root=tmp_path
    )
    assert (
        stale["status"] == "INCONCLUSIVE"
        and stale["evidence"]["instrument_import"]["shared_time_evidence"]["status"]
        == "UNVERIFIED"
    )


def test_ambiguous_duplicate_source_header_is_reported_without_picking_the_first_column(
    tmp_path,
):
    reg, _, ref = make_station(tmp_path, fmt="json")
    cap = json.loads((tmp_path / ref).read_bytes())
    h, rows, m = vendor(tmp_path, reg, cap)
    h.append("Amount")
    for r in rows:
        r.append("9.0")
    data = derive(tmp_path, reg, cap, h, rows, m)
    assert "ambiguous_source_column" in data["issues"]
    assert data["coverage"]["expected"] == len(data["coverage"]["incomplete"]) == 24
    assert all(r["value"] is None for r in data["rows"])
