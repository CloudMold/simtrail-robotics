"""Cross-check horizontal center of pressure against one published quiet-standing trial."""

import argparse
import csv
import hashlib
import io
import json
import math
import re
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen

from simtrail.weighing import project_vertical_resultant

REV = "966a232eea2fea9c4a533c69af8e7968983cca4b"
SOURCE = (
    f"https://raw.githubusercontent.com/BMClab/datasets/{REV}/BDS/data/BDS00001.txt"
)
SIZE = 521_067
DIGEST = "479a8ae24f0804c27a3b46166ec079f2f48db7fc85047ee4e46ed6bb93bd750b"
HEADER = (
    "Time[s]",
    "Fx[N]",
    "Fy[N]",
    "Fz[N]",
    "Mx[Nm]",
    "My[Nm]",
    "Mz[Nm]",
    "COPx[cm]",
    "COPy[cm]",
)
HALF_QUANTUM = Fraction(1, 2_000_000)


def read_source(path):
    if path is not None:
        with path.open("rb") as stream:
            raw = stream.read(SIZE + 1)
    else:
        raw = bytearray()
        # Resume a prematurely closed HTTP response at the exact next byte. Each range
        # is scoped to this one immutable file; a server ignoring Range cannot duplicate data.
        for _ in range(4):
            offset = len(raw)
            headers = {"Accept-Encoding": "identity"}
            url = SOURCE
            if offset:
                headers["Range"] = f"bytes={offset}-{SIZE - 1}"
                url += f"?simtrail-resume={offset}"
            with urlopen(Request(url, headers=headers), timeout=30) as stream:
                if offset and (
                    stream.status != 206
                    or stream.headers.get("Content-Range")
                    != f"bytes {offset}-{SIZE - 1}/{SIZE}"
                ):
                    raise ValueError(
                        "Server did not resume at the correct source byte."
                    )
                while len(raw) <= SIZE:
                    data = stream.read(min(65536, SIZE + 1 - len(raw)))
                    if not data:
                        break
                    raw.extend(data)
            if len(raw) >= SIZE:
                break
    if len(raw) != SIZE or hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Input is not the pinned BDS00001.txt.")
    return bytes(raw)


def bound(force, moment):
    # Half a unit in the last printed place for F [N], M [N m] and reported CoP [cm].
    return (
        1000 * HALF_QUANTUM * (force + abs(moment)) / (force * (force - HALF_QUANTUM))
        + 10 * HALF_QUANTUM
    )


def vector(vals):
    return [float(v) for v in vals]


def audit(raw):
    reader = csv.reader(io.StringIO(raw.decode("ascii")), delimiter="\t")
    if tuple(next(reader)) != HEADER:
        raise ValueError("Unexpected instrument columns.")
    residuals = [[], []]
    bounds = [[], []]
    controls = {"reversed_x_moment_sign": 0, "publisher_cm_treated_as_mm": 0}
    violations = 0
    forces = []
    first = None
    last_time = None
    for i, row in enumerate(reader):
        if len(row) != len(HEADER) or any(
            not re.fullmatch(r"-?\d+\.\d{6}", x) for x in row[1:]
        ):
            raise ValueError("Unexpected export precision or column count.")
        t = Fraction(row[0])
        if t != Fraction(i + 1, 100):
            raise ValueError("Expected one chronological 100 Hz record.")
        force, mx, my = map(Fraction, row[3:6])
        if force <= HALF_QUANTUM:
            raise ValueError(
                "Vertical force too close to zero for the rounded-input ratio."
            )
        # Ratios are in metres. No fictitious corner loads or support polygon are inferred.
        in_metres = project_vertical_resultant(force, -my, mx)
        computed = tuple(v * 1000 for v in in_metres)
        published = tuple(Fraction(v) * 10 for v in row[7:9])
        eps = (bound(force, my), bound(force, mx))
        errs = tuple(abs(a - b) for a, b in zip(computed, published, strict=True))
        violations += any(a > b for a, b in zip(errs, eps, strict=True))
        controls["reversed_x_moment_sign"] += abs(-computed[0] - published[0]) > eps[0]
        controls["publisher_cm_treated_as_mm"] += any(
            abs(a - b / 10) > e
            for a, b, e in zip(computed, published, eps, strict=True)
        )
        for axis in (0, 1):
            residuals[axis].append(errs[axis])
            bounds[axis].append(eps[axis])
        forces.append(force)
        if first is None:
            first = {
                "time_s": float(t),
                "Fz_N": float(force),
                "Mx_Nm": float(mx),
                "My_Nm": float(my),
                "computed_xy_mm": vector(computed),
                "publisher_xy_mm": vector(published),
            }
        last_time = t
    if (
        len(forces) != 6000
        or violations
        or any(n != len(forces) for n in controls.values())
    ):
        raise ValueError(
            "A published row or a deliberate conversion control differed from expectations."
        )
    per_axis = {}
    for label, err, limits in zip(("x", "y"), residuals, bounds, strict=True):
        max_index = max(range(len(err)), key=err.__getitem__)
        per_axis[label] = {
            "maximum_absolute_discrepancy_mm": float(err[max_index]),
            "worst_row_zero_based": max_index,
            "worst_time_s": (max_index + 1) / 100,
            "bound_at_worst_row_mm": float(limits[max_index]),
            "maximum_rounding_bound_mm": float(max(limits)),
            "rms_discrepancy_mm": math.sqrt(
                math.fsum(float(x) ** 2 for x in err) / len(err)
            ),
        }
    return {
        "scope": "published_force_moment_to_CoP_arithmetic",
        "source": SOURCE,
        "sha256": DIGEST,
        "license": "CC BY 4.0",
        "source_bytes": len(raw),
        "rows": len(forces),
        "first_time_s": first["time_s"],
        "last_time_s": float(last_time),
        "force_z_range_N": vector([min(forces), max(forces)]),
        "first_row": first,
        "axes": per_axis,
        "rows_outside_display_rounding_bound": violations,
        "deliberate_conversion_errors_rows_outside_bound": controls,
        "station_measurement": "not_assessed",
        "robot_balance": "not_assessed",
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True, help="New output directory.")
    p.add_argument(
        "--input", type=Path, help="Original text file for fully offline replay."
    )
    args = p.parse_args()
    out = args.out.absolute()
    if out.exists() or out.is_symlink():
        p.error("Choose a new output directory.")
    raw = read_source(args.input)
    report = audit(raw)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp) / "trial"
        stage.mkdir()
        (stage / "BDS00001.txt").write_bytes(raw)
        (stage / "comparison.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf8"
        )
        stage.rename(out)
    print(
        f"{report['rows']} rows, {report['rows_outside_display_rounding_bound']} outside the published-column rounding bound."
    )
    for label, data in report["axes"].items():
        print(
            f"{label}: maximum discrepancy {data['maximum_absolute_discrepancy_mm']:.10f} mm"
        )


if __name__ == "__main__":
    main()
