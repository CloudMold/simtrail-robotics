"""Generate and replay synthetic XL330 receipts. Never opens a serial device."""

import argparse
import base64
import hashlib
import json
from html import escape
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory
from typing import NamedTuple

from simtrail import servo_evidence, servo_probe, servo_roster
from simtrail.quality_video import _png


class Specimen(NamedTuple):
    tag: str
    side: str
    expected: int
    simulated: int
    fault: str | None
    acquisition_id: str


# Fixed version-4 fixture UUIDs keep repeated offline demonstrations byte-identical.
SPECIMENS = [
    Specimen("A1", "inlet", 1190, 1190, None, "2139a7b1-fd63-48a8-92d1-e05cfddb8df4"),
    Specimen("B2", "outlet", 1200, 1200, None, "d02d403d-8562-4fd0-af1b-932351cd624c"),
    Specimen(
        "C3", "spare-one", 1200, 1190, None, "ea4b6691-3475-4136-b274-dd36274c1121"
    ),
    Specimen(
        "D4", "spare-two", 1190, 1190, "silence", "2b8e82e2-80d3-46ba-aa49-2b10d99428b9"
    ),
    Specimen(
        "E5", "spare-three", 1200, 1200, "crc", "ae61248c-882f-485a-8b1b-0f9d4a767378"
    ),
]
RATE, ADDRESS, WINDOW_MS = 1_000_000, 17, 20
BUS = "display-loop"
UNIT = "fictional-window-display"
REV = "demo-frame-r1"
# A compact 3-by-5 typeface produces human-readable, distinct simulated tag images.
FONT = {
    "A": "010101111101101",
    "B": "110101110101110",
    "C": "011100100100011",
    "D": "110101101101110",
    "E": "111100110100111",
    "1": "010110010010111",
    "2": "110001010100111",
    "3": "110001010001110",
    "4": "101101111001001",
    "5": "111100110001110",
}


def tag_image(tag):
    scale = 5
    width = (4 * len(tag) + 3) * scale
    height = 9 * scale
    pixels = bytearray([240]) * (width * height)
    for i, c in enumerate(tag):
        for j, bit in enumerate(FONT[c]):
            if bit == "1":
                x = (2 + i * 4 + j % 3) * scale
                y = (2 + j // 3) * scale
                for row in range(y, y + scale):
                    pixels[row * width + x : row * width + x + scale] = (
                        bytes([34]) * scale
                    )
    return _png(width, height, pixels)


def raw_file(root, ref, data):
    path = root / ref
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"ref": ref, "sha256": hashlib.sha256(data).hexdigest()}


def document(root, ref, value):
    return raw_file(
        root,
        ref,
        (
            json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode(),
    )


def status_reply(payload):
    """Emit only a simulated protocol-2 status packet with error byte zero."""
    body = (b"\x55\x00" + payload).replace(b"\xff\xff\xfd", b"\xff\xff\xfd\xfd")
    packet = (
        b"\xff\xff\xfd\x00"
        + bytes([ADDRESS])
        + (len(body) + 2).to_bytes(2, "little")
        + body
    )
    crc = 0
    for b in packet:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x8005 if crc & 0x8000 else 0)) & 0xFFFF
    return packet + crc.to_bytes(2, "little")


def operation(name, request, reply, started):
    tx = started + 3_000_000
    return {
        "operation": name,
        "tx_hex": request.hex(),
        "tx_count": len(request),
        "pre_rx_hex": "",
        "rx_hex": reply.hex(),
        "started_ns": started,
        "tx_ns": tx,
        "first_rx_ns": tx + 1_000_000 if reply else None,
        "last_rx_ns": tx + 1_100_000 if reply else None,
        "ended_ns": tx + WINDOW_MS * 1_000_000,
        "transport_error": None if reply else "no_response",
    }


def trace(reg, pin, tag_link, item):
    model = item.simulated.to_bytes(2, "little")
    firmware = bytes([42])
    ping = status_reply(model + firmware) if item.fault != "silence" else b""
    ops = [operation("ping", servo_probe.ping_request(ADDRESS), ping, 0)]
    if ping:
        read = status_reply(model + bytes(4) + firmware + bytes([ADDRESS]))
        if item.fault == "crc":
            read = read[:-1] + bytes([read[-1] ^ 0x40])
        ops.append(
            operation(
                "read_identity",
                servo_probe.identity_request(ADDRESS),
                read,
                ops[0]["ended_ns"],
            )
        )
    return {
        "schema": servo_probe.SCHEMA,
        "protocol": servo_probe.PROTOCOL,
        "port": "virtual-isolated-socket",
        "baudrate": RATE,
        "target_id": ADDRESS,
        "timeout_ms": WINDOW_MS,
        "recorded_at": f"2026-01-11T08:{SPECIMENS.index(item):02d}:00Z",
        "identity": {
            **{
                k: reg[k]
                for k in (
                    "source",
                    "unit_id",
                    "piece_id",
                    "run_id",
                    "fixture_id",
                    "fixture_revision",
                )
            },
            "bus_id": "single-test-socket",
            "registration_sha256": pin,
            "acquisition_id": item.acquisition_id,
            "operator_id": "scripted-reader",
            "isolation": "single_tagged_specimen",
            "tag_evidence": tag_link,
        },
        "operations": ops,
    }


def specimen(root, item):
    stem = f"cases/{item.tag}"
    reg = {
        "schema": "simtrail.servo-registration/1",
        "profile": "fictional-display-jig",
        "source": "synthetic",
        "unit_id": UNIT,
        "piece_id": "demo-piece-" + item.tag,
        "lot_id": "fictional-delivery",
        "part_id": "display-shutter",
        "side": item.side,
        "hardware_revision": REV,
        "fixture_id": "virtual-socket",
        "fixture_revision": "simulation-1",
        "run_id": "demo-read-" + item.tag,
        "bus_id": BUS,
        "expected_model_number": item.expected,
    }
    registered = document(root, stem + "/registration.json", reg)
    tag = raw_file(root, stem + "/tag.png", tag_image(item.tag))
    original = trace(reg, registered["sha256"], tag, item)
    acquired = document(root, stem + "/trace.json", original)
    index, report = servo_evidence.build_servo(
        registered["ref"],
        acquired["ref"],
        expected_registration_sha256=registered["sha256"],
        evidence_root=root,
        run_id=reg["run_id"],
    )
    evidence = document(root, stem + "/index.json", index)
    replay = servo_evidence.replay_servo(
        evidence["ref"],
        expected_index_sha256=evidence["sha256"],
        expected_registration_sha256=registered["sha256"],
        evidence_root=root,
    )
    if replay != report:
        raise ValueError("The indexed receipt did not replay to the same report.")
    document(root, stem + "/report.json", report)
    return reg, evidence, report


def build(root):
    receipts = [specimen(root, i) for i in SPECIMENS]
    slots = []
    observed = []
    # Only the first two successful, distinct acquisitions belong on this assembly.
    for reg, link, _ in receipts[:2]:
        sid = reg["side"]
        slots.append(
            {
                **{
                    k: reg[k]
                    for k in (
                        "part_id",
                        "side",
                        "piece_id",
                        "lot_id",
                        "bus_id",
                        "expected_model_number",
                    )
                },
                "slot_id": sid,
                "group_id": "display-pair",
                "expected_primary_id": ADDRESS,
                "expected_baudrate": RATE,
            }
        )
        observed.append({"slot_id": sid, "evidence": link})
    roster = document(
        root,
        "roster.json",
        {
            "schema": servo_roster.SCHEMA,
            "source": "synthetic",
            "unit_id": UNIT,
            "assembly_revision": REV,
            "slots": slots,
        },
    )
    observations = document(
        root,
        "observations.json",
        {
            "schema": servo_roster.OBSERVATIONS,
            "roster_sha256": roster["sha256"],
            "slots": observed,
        },
    )
    result = servo_roster.evaluate(
        roster["ref"],
        observations["ref"],
        evidence_root=root,
        expected_roster_sha256=roster["sha256"],
        expected_observations_sha256=observations["sha256"],
    )
    document(root, "roster-report.json", result)
    html = render(root, [r for _, _, r in receipts], result)
    (root / "example.html").write_text(html, encoding="utf-8")
    summary = {
        "source": "synthetic",
        "pieces": {
            item.tag: rep["status"] for item, (_, _, rep) in zip(SPECIMENS, receipts)
        },
        "roster": result["status"],
        "issues": [i["code"] for i in result["issues"]],
    }
    document(root, "summary.json", summary)
    return summary


def model(number):
    if number is None:
        return "未证实 / Unconfirmed"
    return f"{servo_probe.MODELS.get(number, 'Unknown model')} ({number})"


def render(root, reports, roster):
    statuses = {
        "PASS": "符合 / Pass",
        "FAIL": "异常 / Fail",
        "INCONCLUSIVE": "证据不足 / Inconclusive",
    }
    explanations = {
        "identity_matches": "两次型号和固件一致，读回地址正确。",
        "wrong_model": "回包报告的型号与订单不同。",
        "no_response": "等待时间结束，未收到回包。",
        "crc_mismatch": "PING 有效，控制表返回字节的 CRC 校验失败。",
    }
    rows = []
    raw = []
    for item, report in zip(SPECIMENS, reports):
        folder = root / "cases" / item.tag
        trace_doc = json.loads((folder / "trace.json").read_text())
        picture = base64.b64encode((folder / "tag.png").read_bytes()).decode("ascii")
        reported = model(report["observed_model_number"])
        if (
            report["observed_model_number"] is not None
            and report["observed_id"] is None
        ):
            reported += " · 仅 PING / PING only"
        rows.append(f'''<tr>
<th scope="row"><img src="data:image/png;base64,{picture}" alt="{item.tag}" width="55" height="45"></th>
<td>{escape(model(report["expected_model_number"]))}</td><td>{escape(reported)}</td>
<td><b class="{report["status"]}">{escape(statuses[report["status"]])}</b></td><td>{escape(explanations.get(report["reason"], report["reason"]))}</td></tr>''')
        ops = []
        for op in trace_doc["operations"]:
            reply = bytes.fromhex(op["rx_hex"]).hex(" ").upper() or "∅"
            ops.append(
                f"<li>{escape(op['operation'])} · TX <code>{bytes.fromhex(op['tx_hex']).hex(' ').upper()}</code> · RX <code>{reply}</code></li>"
            )
        raw.append(
            f"<details><summary>{item.tag} · {len(ops)} 次请求 / requests</summary><ul>{''.join(ops)}</ul></details>"
        )
    collision = next(i for i in roster["issues"] if i["code"] == "duplicate_primary_id")
    template = Template(
        Path(__file__).with_name("template.html").read_text(encoding="utf-8")
    )
    return template.substitute(
        rows="".join(rows),
        raw="".join(raw),
        bus=escape(collision["details"]["bus_id"]),
        address=collision["details"]["primary_id"],
        roster_status=escape(statuses[roster["status"]]),
        slots=escape(" + ".join(collision["slots"])),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New or empty directory.")
    output = parser.parse_args().directory.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        parser.error("Choose a new or empty output directory.")
    with TemporaryDirectory(dir=output.parent) as temp:
        folder = Path(temp) / "receipts"
        folder.mkdir()
        summary = build(folder)
        folder.replace(output)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
