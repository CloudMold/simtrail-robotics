"""Optional, inference-only MuJoCo quadruped with an upstream TorchScript actor."""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import urllib.request
from http.client import IncompleteRead
from pathlib import Path
from xml.etree import ElementTree as ET

import mujoco
import numpy as np


MENAGERIE = "https://raw.githubusercontent.com/google-deepmind/mujoco_menagerie/79a68d43c43bf2a2b281495be4c0fe7759506db2/unitree_go2"
RL_SAR = "https://raw.githubusercontent.com/fan-ziqi/rl_sar/376d42c9b128f963ab08579762d5a216a976ce39"
# The upstream robot has explicit inertial and collision geometry for every link.
# Physics and top-down replay need no high-resolution mesh downloads.
FILES = {
    "go2.xml": (f"{MENAGERIE}/go2.xml", "50adb09a4365293e2acdaf2010ae35a82b0f09fea18ae51806fef91e310ed04a"),
    "policy.pt": (f"{RL_SAR}/policy/go2/robot_lab/policy.pt", "9f14cb95e74ac9e5e30954da0fc0c33eaa41e337852ebed19fcee869279ade0b"),
    "menagerie.LICENSE": (f"{MENAGERIE}/LICENSE", "7e2dfda59b98e38d123f539b59ecb637ffd8908d19e09f7765884a309f010d40"),
    "rl-sar.LICENSE": (f"{RL_SAR}/LICENSE", "6c18491053290fe1bada9775674b2b14493c4f0fdeab41e013dd5d4c82461d57"),
}
_ACTUATORS = tuple(
    f"{leg}_{axis}" for leg in ("FR", "FL", "RR", "RL") for axis in ("hip", "thigh", "calf")
)

SETUP = "Run python -m simtrail.go2 fetch to install the pinned Go2 assets."


def cache_dir() -> Path:
    default = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "simtrail"
    return Path(os.environ.get("SIMTRAIL_CACHE_DIR", default)) / "go2-v1"


def _read_verified(path: Path, digest: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Go2 asset {path.name} failed SHA-256 verification. {SETUP}")
    return data


def assets_available() -> bool:
    try:
        for name, (_, digest) in FILES.items():
            _read_verified(cache_dir() / name, digest)
        return True
    except (OSError, ValueError):
        return False


def fetch_assets() -> Path:
    """Install verified public files atomically. Simulation itself never downloads."""
    target = cache_dir()
    target.mkdir(parents=True, exist_ok=True)
    for name, (url, digest) in FILES.items():
        try:
            _read_verified(target / name, digest)
            continue
        except (OSError, ValueError):
            pass
        last_error = None
        for attempt in range(3):
            try:
                source = url if attempt == 0 else f"{url}?simtrail={attempt}"
                if attempt == 2 and shutil.which("curl"):
                    # Some proxies truncate Python TLS streams. Both transports
                    # fetch the same public revision and verify the same digest.
                    data = subprocess.check_output([
                        "curl", "--fail", "--silent", "--show-error", "--location",
                        "--max-time", "30", "--max-filesize", "4194304", source,
                    ])
                else:
                    request = urllib.request.Request(
                        source, headers={"Accept-Encoding": "identity", "User-Agent": "SimTrail-Go2/1"}
                    )
                    with urllib.request.urlopen(request, timeout=30) as response:
                        data = response.read(4 * 1024 * 1024)
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError(f"Go2 download {name} does not match its pinned digest")
                with tempfile.NamedTemporaryFile(dir=target, delete=False) as stream:
                    stream.write(data)
                Path(stream.name).replace(target / name)
                break
            except (OSError, IncompleteRead, subprocess.CalledProcessError, ValueError) as exc:
                last_error = exc
        else:
            raise ValueError(f"Could not install {name} from the pinned public source: {last_error}")
    return target


def _make_model(xml: bytes, world: dict) -> mujoco.MjModel:
    from .rover import add_arena

    document = ET.fromstring(xml)
    assets = document.find("asset")
    for mesh in assets.findall("mesh"):
        assets.remove(mesh)
    for body in document.iter("body"):
        for geom in body.findall("geom[@class='visual']"):
            body.remove(geom)
    # Flat-ground simulation dynamics for this actor. See docs/GO2.md.
    document.find("option").set("timestep", "0.005")
    default = document.find("default/default[@class='go2']")
    default.find("joint").set("damping", "0.1")
    default.find("geom").set("friction", "0.4")
    foot = default.find("default[@class='collision']/default[@class='foot']/geom")
    foot.set("friction", "0.4 0.02 0.01")
    foot.attrib.pop("solimp")
    add_arena(document.find("worldbody"), world)
    return mujoco.MjModel.from_xml_string(ET.tostring(document, encoding="unicode"))


class Go2:
    """12 torque actuators driven by a frozen learned policy. Local simulation only."""

    radius = 0.38
    dt = 0.02
    joint_names = tuple(name + "_joint" for name in _ACTUATORS)

    def __init__(self, world: dict):
        try:
            import torch
        except ImportError as exc:
            raise ValueError("Go2 requires the optional torch dependency. Install simtrail[go2].") from exc
        self._torch = torch
        try:
            files = {name: _read_verified(cache_dir() / name, digest) for name, (_, digest) in FILES.items()}
        except OSError as exc:
            raise ValueError(f"Go2 assets are unavailable. {SETUP}") from exc
        self._actor = torch.jit.load(io.BytesIO(files["policy.pt"]), map_location="cpu").eval()
        self.model = _make_model(files["go2.xml"], world)
        self.data = mujoco.MjData(self.model)
        self._motors = np.array([self.model.actuator(name).id for name in _ACTUATORS])
        joints = [self.model.joint(name) for name in self.joint_names]
        self._positions = np.array([j.qposadr.item() for j in joints])
        self._velocities = np.array([j.dofadr.item() for j in joints])
        self._base = self.model.body("base").id
        self._barriers = {i for i in range(self.model.ngeom) if self.model.geom(i).name.startswith("barrier_")}
        self._neutral = np.tile([0.0, 0.8, -1.5], 4)
        self._scale = np.tile([0.125, 0.25, 0.25], 4)
        self._last = np.zeros(12, dtype=np.float32)
        self._obs = np.zeros((1, 45), dtype=np.float32)
        self.collision_count = 0
        self._touching = False
        self.fallen = False
        self.data.qpos[:2] = world["start"]
        self.data.qpos[self._positions] = self._neutral
        mujoco.mj_forward(self.model, self.data)
        feet = [self.model.geom(leg).id for leg in ("FR", "FL", "RR", "RL")]
        self.data.qpos[2] -= min(self.data.geom_xpos[i, 2] - self.model.geom_size[i, 0] for i in feet)
        mujoco.mj_forward(self.model, self.data)

    def pose(self) -> tuple[float, float, float]:
        rotation = self.data.xmat[self._base].reshape(3, 3)
        return (float(self.data.qpos[0]), float(self.data.qpos[1]), float(np.arctan2(rotation[1, 0], rotation[0, 0])))

    def joint_positions(self) -> list[float]:
        """Measured joint angles in radians, in the order given by joint_names."""
        return self.data.qpos[self._positions].tolist()

    def step(self, v: float, w: float) -> None:
        if not np.isfinite([v, w]).all():
            raise ValueError("Go2 expects finite forward and yaw-rate commands")
        d = self.data
        rotation = d.xmat[self._base].reshape(3, 3)
        obs = self._obs[0]
        obs[:3] = d.qvel[3:6] * 0.25
        obs[3:6] = -rotation[2, :]
        obs[6:9] = (np.clip(v, -0.4, 0.65), 0.0, np.clip(w, -1.5, 1.5))
        obs[9:21] = d.qpos[self._positions] - self._neutral
        obs[21:33] = d.qvel[self._velocities] * 0.05
        obs[33:45] = self._last
        np.clip(obs, -100, 100, out=obs)
        with self._torch.inference_mode():
            action = self._actor(self._torch.from_numpy(self._obs)).numpy().reshape(12)
        if not np.isfinite(action).all():
            raise RuntimeError("Go2 actor returned non-finite joint targets")
        np.clip(action, -100, 100, out=self._last)
        targets = self._neutral + self._last * self._scale
        touching = False
        for _ in range(4):
            torque = 20 * (targets - d.qpos[self._positions]) - 0.5 * d.qvel[self._velocities]
            d.ctrl[self._motors] = np.clip(torque, -23.5, 23.5)
            mujoco.mj_step(self.model, d)
            touching |= any(c.geom1 in self._barriers or c.geom2 in self._barriers for c in d.contact)
        self.collision_count += int(touching and not self._touching)
        self._touching = touching
        self.fallen |= bool(d.qpos[2] < 0.14 or d.xmat[self._base, 8] < 0.45)

    def close(self) -> None:
        """MuJoCo and TorchScript use Python-managed memory; there is no viewer."""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["fetch"])
    parser.parse_args()
    print(fetch_assets())
