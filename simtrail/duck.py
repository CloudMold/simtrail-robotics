"""Headless Open Duck Mini V2 IMU-delay sweep. Uses pinned public source files."""

import argparse
from collections import deque
from hashlib import sha256
import json
from http.client import IncompleteRead
from importlib.metadata import version
import math
import os
import subprocess
from pathlib import Path
import tempfile
from urllib.parse import urlsplit
from urllib.request import urlopen
from xml.etree import ElementTree as ET

import mujoco
import numpy as np

HARDWARE = "https://raw.githubusercontent.com/apirrone/Open_Duck_Mini/b23317a485b3cec7d8417f352478778b3475173c/"
PLAYGROUND = "https://raw.githubusercontent.com/apirrone/Open_Duck_Playground/b9be205ac64488c23504ca42e5ec790337adeec3/"
XML_BASE = PLAYGROUND + "playground/open_duck_mini_v2/xmls/"
ROBOT = "open_duck_mini_v2_backlash.xml"
SCENE = "scene_flat_terrain_backlash.xml"
FOOT = "foot_bottom_tpu.stl"
ACTOR = "BEST_WALK_ONNX_2.onnx"
FILES = {
    ROBOT: (
        XML_BASE + ROBOT,
        "11e922dc9524716e9f54b2fd8be54133fa65efbc61de96ddc846d991de1c9d38",
    ),
    SCENE: (
        XML_BASE + SCENE,
        "33af97247d6a876cf47c9e37185cb71bd09f6793bc0f62d90cbe2a91caa3ba63",
    ),
    FOOT: (
        XML_BASE + "assets/" + FOOT,
        "dfa3c58757e1d838b462d225c2dbfbb517e8fc57e3c6a9979c4894c801386e8a",
    ),
    ACTOR: (
        HARDWARE + ACTOR,
        "3c606f9381a1710cc8fecdb7442787dcbfce3ee9bc02a6f1224774ab2b3a1067",
    ),
    "hardware.LICENSE": (
        HARDWARE + "LICENSE",
        "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4",
    ),
}
SPEEDS = (0.08, 0.12, 0.15)
DELAYS = (0, 20, 40, 80, 120, 160)
DURATION = 8
CONTROL_HZ = 50
PHYSICS_DT = 0.002
FALL_TILT = 60
FALL_HEIGHT = 0.08


def cache_dir():
    return (
        Path(os.environ.get("SIMTRAIL_CACHE_DIR", Path.home() / ".cache" / "simtrail"))
        / "duck-delay-v1"
    )


def verified(data, digest, name):
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch for {name}")
    return data


def _download(url, digest, name, git_dir):
    # Some HTTP intermediaries truncate large raw files. Fall back to the
    # upstream Git object transport, still requiring the identical byte digest.
    for address in (url, url + "?simtrail=retry"):
        try:
            with urlopen(address, timeout=30) as stream:
                return verified(stream.read(2_000_000), digest, name)
        except (IncompleteRead, OSError, ValueError):
            pass
    owner, project, revision, file_path = urlsplit(url).path.lstrip("/").split("/", 3)
    repository = Path(git_dir) / project
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1")

    def git(*args, capture=False):
        return subprocess.run(
            ["git", "-c", "credential.helper=", "-C", str(repository), *args],
            check=True,
            env=env,
            timeout=120,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        ).stdout

    try:
        if not repository.exists():
            repository.mkdir()
            git("init", "-q")
            git("remote", "add", "origin", f"https://github.com/{owner}/{project}.git")
            git("config", "remote.origin.promisor", "true")
            git("config", "remote.origin.partialclonefilter", "blob:none")
            git(
                "fetch",
                "-q",
                "--no-tags",
                "--depth=1",
                "--filter=blob:none",
                "origin",
                revision,
            )
        return verified(
            git("show", f"{revision}:{file_path}", capture=True), digest, name
        )
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ValueError(
            f"Unable to download and verify {name} from {url}. Check internet access and Git."
        ) from exc


def fetch(root):
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="simtrail-duck-fetch-") as work:
        for name, (url, digest) in FILES.items():
            path = root / name
            if path.is_file() and sha256(path.read_bytes()).hexdigest() == digest:
                continue
            data = _download(url, digest, name, work)
            with tempfile.NamedTemporaryFile(dir=root, delete=False) as stream:
                stream.write(data)
                tmp = Path(stream.name)
            tmp.replace(path)


def load(root):
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise ValueError(
            "Install the duck extra to use the pretrained ONNX actor."
        ) from exc
    if not all((root / name).is_file() for name in FILES):
        raise ValueError(
            "Missing duck assets. Run python -m simtrail.duck fetch first."
        )
    files = {
        name: verified((root / name).read_bytes(), digest, name)
        for name, (_, digest) in FILES.items()
    }
    robot = ET.fromstring(files[ROBOT])
    # All moving links have explicit inertias. Remove only non-contact visual
    # meshes. Retain the upstream collision foot mesh and both feet's geometry.
    for body in robot.iter("body"):
        for geom in list(body.findall("geom")):
            if geom.get("class") == "visual":
                body.remove(geom)
    for assets in robot.findall("asset"):
        for mesh in list(assets.findall("mesh")):
            if mesh.get("file") != FOOT:
                assets.remove(mesh)
    robot.find("compiler").set("meshdir", ".")
    model = mujoco.MjModel.from_xml_string(
        files[SCENE].decode(),
        {
            ROBOT: ET.tostring(robot),
            FOOT: files[FOOT],
        },
    )
    model.opt.timestep = PHYSICS_DT
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    actor = ort.InferenceSession(
        files[ACTOR], options, providers=["CPUExecutionProvider"]
    )
    if (
        model.nu != 14
        or actor.get_inputs()[0].shape != [1, 101]
        or actor.get_outputs()[0].shape != [1, 14]
    ):
        raise ValueError("Unexpected duck model or actor interface.")
    return model, actor


def rounded(v):
    return np.round(v, 5).tolist()


def trial(model, actor, speed, delay):
    if type(delay) is not int or delay not in DELAYS or speed not in SPEEDS:
        raise ValueError(
            "Use one of the fixed command speeds and delay levels in the sweep."
        )
    return _run_trial(model, actor, speed, delay)


def _run_trial(
    model,
    actor,
    speed,
    delay,
    *,
    command=None,
    imu_filter=None,
    record_motion=False,
    instrumentation=None,
):
    """Shared physical loop. Optional filters receive the already-delayed IMU only."""
    data = mujoco.MjData(model)
    mujoco.mj_resetDataKeyframe(model, data, model.key("home").id)
    if instrumentation is not None:
        instrumentation.initialize(model, data)
    mujoco.mj_forward(model, data)
    rest = data.ctrl.copy()
    targets = rest.copy()
    previous = np.zeros((3, model.nu))
    joints = model.actuator_trnid[:, 0].copy()
    qadr, vadr = model.jnt_qposadr[joints], model.jnt_dofadr[joints]
    trunk = model.body("trunk_assembly").id
    head = model.body("head_assembly").id
    floor = model.body("floor").id
    feet = [model.body(n).id for n in ("foot_assembly", "foot_assembly_2")]
    foot_geoms = [
        next(
            i
            for i in range(model.ngeom)
            if model.geom_bodyid[i] == b
            and model.geom_type[i] == mujoco.mjtGeom.mjGEOM_MESH
        )
        for b in feet
    ]
    anchors = {
        f"{side}_{label}": model.joint(f"{side}_{joint}").id
        for side in ("left", "right")
        for label, joint in [("hip", "hip_pitch"), ("knee", "knee"), ("ankle", "ankle")]
    }
    initial_x = data.xpos[trunk, 0]
    frames = []
    max_tilt = 0.0
    fall_s = None
    delay_ticks = delay * CONTROL_HZ // 1000
    samples = deque(maxlen=delay_ticks + 1)
    motion = [{"t": 0.0, "x": 0.0}] if record_motion else None

    def measure():
        tilt = math.degrees(math.acos(float(np.clip(data.xmat[trunk, 8], -1, 1))))
        return tilt, data.xpos[trunk, 2]

    def frame(t, tilt):
        points = {key: rounded(data.xanchor[j]) for key, j in anchors.items()}
        points.update(
            trunk=rounded(data.xpos[trunk]),
            head=rounded(data.xipos[head]),
            left_foot=rounded(data.geom_xpos[foot_geoms[0]]),
            right_foot=rounded(data.geom_xpos[foot_geoms[1]]),
        )
        return dict(
            t=round(t, 3),
            tilt_deg=round(tilt, 3),
            points=points,
            trunk_quat=rounded(data.xquat[trunk]),
            head_quat=rounded(data.xquat[head]),
        )

    frames.append(frame(0, measure()[0]))
    fixed_ticks = instrumentation.probe_ticks if instrumentation is not None else None
    ticks = fixed_ticks if fixed_ticks is not None else DURATION * CONTROL_HZ
    for tick in range(1, ticks + 1):
        for _ in range(10):
            mujoco.mj_step(model, data)
        mujoco.mj_forward(model, data)
        t = tick / CONTROL_HZ
        if motion is not None:
            motion.append(
                {
                    "t": round(t, 3),
                    "x": round(float(data.xpos[trunk, 0] - initial_x), 6),
                }
            )
        tilt, height = measure()
        max_tilt = max(tilt, max_tilt)
        fell = tilt >= FALL_TILT or height < FALL_HEIGHT
        if tick % 5 == 0 or fell:
            frames.append(frame(t, tilt))
        if fell and fixed_ticks is None:
            fall_s = t
            break
        imu = np.concatenate(
            [data.sensor("gyro").data, data.sensor("accelerometer").data]
        )
        imu[3] += (
            1.3  # fixed X-axis accelerometer calibration used by the upstream walking controller
        )
        samples.append(imu)
        # Before history fills, hold the first measured sample (no synthetic zeros).
        pairs = {
            frozenset((model.geom_bodyid[c.geom1], model.geom_bodyid[c.geom2]))
            for c in data.contact
        }
        contacts = [float(frozenset((b, floor)) in pairs) for b in feet]
        phase = (
            (tick % 27) * 2 * math.pi / 27
        )  # upstream reference period 0.54 s at 50 Hz
        requested = speed if command is None else command(tick)
        q = data.qpos[qadr] - rest
        dq = data.qvel[vadr] * 0.05
        delivered = samples[0]
        if instrumentation is not None:
            instrumentation.observe(
                tick,
                delivered,
                requested,
                q,
                dq,
                previous.ravel(),
                targets - rest,
                contacts,
                phase,
            )
        if imu_filter is not None:
            delivered = imu_filter(
                delivered, requested, q, dq, previous.ravel(), contacts, phase
            )
        obs = np.concatenate(
            (
                delivered,
                [requested, 0, 0, 0, 0, 0, 0],
                q,
                dq,
                previous.ravel(),
                targets,
                contacts,
                [math.cos(phase), math.sin(phase)],
            )
        )
        action = actor.run(None, {"obs": obs[None, :].astype(np.float32)})[0][0]
        if not np.isfinite(action).all():
            raise ValueError("Nonfinite action")
        previous[1:] = previous[:-1].copy()
        previous[0] = action
        increment = 5.24 / CONTROL_HZ
        targets = np.clip(
            rest + action * 0.25, targets - increment, targets + increment
        )
        data.ctrl[:] = (
            targets if instrumentation is None else instrumentation.apply(targets, rest)
        )
    return dict(
        speed_mps=speed,
        delay_ms=delay,
        outcome="fell" if fall_s is not None else "finished",
        end_s=t,
        fall_s=fall_s,
        forward_m=round(float(data.xpos[trunk, 0] - initial_x), 5),
        max_tilt_deg=round(max_tilt, 3),
        frames=frames,
        **({"motion_samples": motion} if motion is not None else {}),
    )


def sweep(root):
    model, actor = load(root)
    return dict(
        schema="simtrail.duck-delay/1",
        model="Open Duck Mini V2",
        duration_s=DURATION,
        fall=dict(tilt_deg=FALL_TILT, height_m=FALL_HEIGHT),
        default_speed_mps=0.12,
        delays_ms=list(DELAYS),
        speeds_mps=list(SPEEDS),
        source={k: dict(url=u, sha256=h) for k, (u, h) in FILES.items()},
        protocol=dict(
            variable="gyro + accelerometer feedback delay",
            physics_dt_s=PHYSICS_DT,
            control_hz=CONTROL_HZ,
            frame_hz=10,
            world_axes="x forward, y left, z up; metres",
            warmup="first observed IMU sample held until history fills",
            floor="upstream flat floor",
            stop_check_hz=CONTROL_HZ,
            seed=None,
            deterministic=True,
            mujoco=mujoco.__version__,
            onnxruntime=version("onnxruntime"),
            numpy=np.__version__,
        ),
        trials=[
            trial(model, actor, speed, delay) for speed in SPEEDS for delay in DELAYS
        ],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("fetch")
    generate = sub.add_parser("sweep")
    generate.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "fetch":
            fetch(cache_dir())
        else:
            record = sweep(cache_dir())
            args.out.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n"
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=args.out.parent, delete=False
            ) as output:
                output.write(text)
                temp_path = Path(output.name)
            temp_path.replace(args.out)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"duck: {exc}\n")


if __name__ == "__main__":
    main()
