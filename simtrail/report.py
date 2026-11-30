"""Write a portable HTML view of a suite comparison and its measured trajectories."""

import json
from pathlib import Path


def _view_of_run(directory, side):
    relative = Path(side["record"])
    if relative.is_absolute() or ".." in relative.parts or relative.suffix != ".json":
        raise ValueError("Expected a local replay path in the regression report.")
    path = (directory / relative).resolve()
    if not path.is_relative_to(directory.resolve()):
        raise ValueError("Replay path is outside the report.")
    run = json.loads(path.read_text(encoding="utf-8"))
    frames = run["frames"]
    # The viewer needs only the measured base XY and time. The adjacent replay
    # retains every joint angle, waypoint and fingerprint for independent use.
    trace = [[f["t"], f["x"], f["y"]] for f in frames]
    return run["world"], {**side, "trace": trace, "interventions": run.get("tracking", {}).get("events", [])}


def write_report(directory: Path, report: dict) -> None:
    """The generated index works over file://. No JS fetch or external assets."""
    cases = []
    for case in report["cases"]:
        world, baseline = _view_of_run(directory, case["baseline"])
        _, candidate = _view_of_run(directory, case["candidate"])
        cases.append({**case, "world": world, "baseline": baseline, "candidate": candidate})
    data = json.dumps({**report, "cases": cases}, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    # Do not allow mission text, case IDs or observation strings to close the
    # script element. The viewer uses textContent for all dynamic labels.
    data = data.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    template = (Path(__file__).with_name("templates") / "regression.html").read_text(encoding="utf-8")
    (directory / "index.html").write_text(template.replace("<!--REPORT_JSON-->", data), encoding="utf-8")
