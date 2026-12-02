"""Reproduce a simulated long-table instrument export, import it with SimTrail, and replay it."""

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from generate import IDS, document, synthetic_inputs


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_vendor_csv(path, records):
    # This virtual instrument uses its own channel, phase and placement labels.
    # One source timestamp and one measured value belong to each input row.
    phases = {"tare": "PRE", "loaded": "ON", "zero_after": "POST"}
    inputs = {"sw": "CH1", "se": "CH2", "ne": "CH3", "nw": "CH4"}
    placements = {"seat-1": "P1", "seat-2": "P2"}
    header = [
        "Session",
        "Capture UUID",
        "Specimen",
        "Placement",
        "Operation",
        "Elapsed ms",
        "Input",
        "Meter serial",
        "Reading",
        "Reading unit",
    ]
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter=";", lineterminator="\r\n")
        writer.writerow(header)
        for row in records:
            elapsed_ms = format(Decimal(row["t_ns"]).scaleb(-6), "f").replace(".", ",")
            writer.writerow(
                [
                    row["run_id"],
                    row["acquisition_id"],
                    row["unit_id"],
                    placements[row["setup_id"]],
                    phases[row["phase"]],
                    elapsed_ms,
                    inputs[row["support_id"]],
                    row["instrument_id"],
                    row["value"].replace(".", ","),
                    "gram",
                ]
            )


def _cli(root, *args, expected_code=0):
    # Use the installed package and the same command parser an operator calls.
    proc = subprocess.run(
        [sys.executable, "-m", "simtrail", "weighing", *args],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != expected_code:
        raise ValueError(
            f"weighing {args[0]} failed ({proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
        )
    return proc.stdout


def bundle_readme(summary):
    return rf"""# 合成秤台 CSV 示例

打开 `report.zh.html` 查看两次摆位的报告。仪表导出、照片、校准、接触测量和批准值均由脚本模拟。模拟判据结果为 **{summary["status"]}**，实物结果为 **{summary["physical_status"]}**。

`vendor-export.csv` 是模拟仪表的原始长表，使用分号分隔和逗号小数。每一行有独立时间、输入通道、仪器编号与克数。`vendor-map.json` 逐列指定毫秒、三种称量阶段和四个通道。`worksheet.json` 将这次导出的采集编号同两个摆位及现场材料关联。`imported/import-report.json` 列出模板所需的 24 个位置与实际覆盖数。

## 重放本次导入

在已安装支持 `weighing import-csv` 的 SimTrail 环境中，进入解压目录并运行：

```sh
python -m simtrail weighing replay index.json --evidence-root . \
  --expect-index-sha256 {summary["index_sha256"]} \
  --expect-registration-sha256 {summary["registration_sha256"]}
```

要从原 CSV 独立重做一次导入，可写入新目录。保留原始文件和列映射供复核：

```sh
python -m simtrail weighing import-csv --evidence-root . --registration registration.json \
  --expect-registration-sha256 {summary["registration_sha256"]} \
  --source-csv vendor-export.csv --mapping vendor-map.json --form worksheet.json --out my-import
python -m simtrail weighing evaluate --evidence-root . --registration registration.json \
  --expect-registration-sha256 {summary["registration_sha256"]} \
  --acquisition my-import/acquisition.json --index-out my-index.json --out my-report.json
```

## 用相同登记练习新采集

`blank-worksheet.zh.html` 可直接打开和打印。要在浏览器中练习录入另一轮测量，运行下列命令，再打开 `fresh-session/entry.html`。程序在本机分配新的采集 UUID。让本次新摆位的照片、条件记录和读数都使用这个 UUID。包里的 `worksheet.json` 和 `vendor-export.csv` 始终属于原模拟采集，不可用作新摆位的证据。

```sh
python -m simtrail weighing prepare --evidence-root . --registration registration.json \
  --expect-registration-sha256 {summary["registration_sha256"]} --out fresh-session
```

该登记标为 synthetic。实物收货应建立对应实物的登记和测量依据。水平静止称量只支持净质量和水平合力投影，不提供重心高度或运动稳定性结论。
"""


def build(root, case):
    reg, pin, acquisition_id, records, placements = synthetic_inputs(root, case)
    _write_vendor_csv(root / "vendor-export.csv", records)
    (root / "vendor-map.json").write_bytes(
        Path(__file__).with_name("vendor-map.json").read_bytes()
    )
    form = {
        "schema": "simtrail.weighing-worksheet/1",
        "registration_sha256": pin["sha256"],
        "acquisition_id": acquisition_id,
        "operator_id": "scripted-operator",
        "recorded_at": "2026-02-04T10:00:00Z",
        "recording_method": "instrument_export",
        "raw_ref": "vendor-export.csv",
        "format": "csv",
        "setups": [
            {
                "setup_id": p["setup_id"],
                **{
                    k + "_ref": p[k]["ref"]
                    for k in ("placement", "conditions", "footprint")
                },
            }
            for p in placements
        ],
    }
    document(root, "worksheet.json", form)
    shared = [
        "--evidence-root",
        ".",
        "--registration",
        "registration.json",
        "--expect-registration-sha256",
        pin["sha256"],
    ]
    _cli(
        root,
        "import-csv",
        *shared,
        "--form",
        "worksheet.json",
        "--source-csv",
        "vendor-export.csv",
        "--mapping",
        "vendor-map.json",
        "--out",
        "imported",
        expected_code=3 if case == "incomplete" else 0,
    )
    _cli(
        root,
        "evaluate",
        *shared,
        "--acquisition",
        "imported/acquisition.json",
        "--index-out",
        "index.json",
        "--out",
        "report.json",
    )
    index_sha = _sha(root / "index.json")
    replay = json.loads(
        _cli(
            root,
            "replay",
            "index.json",
            "--evidence-root",
            ".",
            "--expect-index-sha256",
            index_sha,
            "--expect-registration-sha256",
            pin["sha256"],
        )
    )
    report = json.loads((root / "report.json").read_bytes())
    if replay != report:
        raise ValueError(
            "Reopening the original export did not reproduce the full report."
        )
    _cli(
        root,
        "replay",
        "index.json",
        "--evidence-root",
        ".",
        "--expect-index-sha256",
        index_sha,
        "--expect-registration-sha256",
        pin["sha256"],
        "--format",
        "html",
        "--language",
        "zh",
        "--out",
        "report.zh.html",
    )
    _cli(
        root,
        "worksheet",
        "--registration",
        "registration.json",
        "--expect-registration-sha256",
        pin["sha256"],
        "--language",
        "zh",
        "--out",
        "blank-worksheet.zh.html",
    )
    mapping = json.loads((root / "imported/import-report.json").read_bytes())
    if report["physical_status"] != "INCONCLUSIVE" or reg["source"] != "synthetic":
        raise ValueError("Example data must retain its synthetic provenance.")
    if (
        report["status"]
        != {"centered": "PASS", "offset": "FAIL", "incomplete": "INCONCLUSIVE"}[case]
    ):
        raise ValueError(
            "Unexpected example assessment. Inspect the report and mapping diagnostics."
        )
    first = report["setups"][0]["report"]
    summary = {
        "source": "synthetic",
        "case": case,
        "status": report["status"],
        "physical_status": report["physical_status"],
        "registration_sha256": pin["sha256"],
        "index_sha256": index_sha,
        "vendor_export_sha256": _sha(root / "vendor-export.csv"),
        "mapping_sha256": _sha(root / "vendor-map.json"),
        "mapping_status": mapping["status"],
        "coverage": mapping["coverage"],
        "first_placement": {
            "mass_mg": first["mass"]["value_mg"],
            "x_um": first["projection"]["x_um"],
            "y_um": first["projection"]["y_um"],
            "margin_interval_um": first["footprint"]["margin_interval_um"],
        },
    }
    document(root, "summary.json", summary)
    (root / "README.md").write_text(bundle_readme(summary), encoding="utf-8")
    return summary


def archive(root, path):
    # Fixed file order, timestamps and permissions keep release bundles reproducible.
    with ZipFile(path, "x", compression=ZIP_DEFLATED, compresslevel=9) as out:
        for src in sorted(p for p in root.rglob("*") if p.is_file()):
            info = ZipInfo(
                src.relative_to(root).as_posix(), date_time=(1980, 1, 1, 0, 0, 0)
            )
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            out.writestr(
                info, src.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New or empty output directory")
    parser.add_argument("--case", choices=tuple(IDS), default="centered")
    parser.add_argument(
        "--zip", type=Path, help="Optional new self-contained ZIP for a release"
    )
    args = parser.parse_args()
    dest = args.directory.resolve()
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        parser.error("Choose a new or empty directory.")
    if args.zip and (args.zip.exists() or args.zip.resolve().is_relative_to(dest)):
        parser.error("Choose a new archive path outside the evidence directory.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as temp:
        root = Path(temp) / "evidence"
        summary = build(root, args.case)
        root.replace(dest)
    if args.zip:
        args.zip.parent.mkdir(parents=True, exist_ok=True)
        archive(dest, args.zip)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
