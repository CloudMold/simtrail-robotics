"""Small differential-drive robots built from original MuJoCo primitives."""

from dataclasses import dataclass
import math
import xml.etree.ElementTree as ET

import mujoco


@dataclass(frozen=True)
class Dimensions:
    scale: float
    radius: float  # conservative XY clearance for planning


PROFILES = {"compact": Dimensions(1.0, 0.15), "wide": Dimensions(1.5, 0.225)}


def _vec(*values: float) -> str:
    if not all(math.isfinite(v) for v in values):
        raise ValueError("scene coordinates must be finite")
    return " ".join(format(v, ".10g") for v in values)


def add_arena(scene: ET.Element, world: dict) -> None:
    """Append the common floor and blocking geometry to a MuJoCo worldbody."""
    ET.SubElement(scene, "geom", name="floor", type="plane", size="4 4 .1",
                  friction=".8 .003 .0002", rgba=".73 .72 .66 1")
    xmin, ymin, xmax, ymax = world["bounds"]
    # Four wall centers sit outside the navigable rectangle so their inner
    # faces exactly agree with the bounds seen by the planner.
    t = 0.08
    width, height = xmax - xmin, ymax - ymin
    blocks = [
        (xmin-t/2, (ymin+ymax)/2, t, height+2*t),
        (xmax+t/2, (ymin+ymax)/2, t, height+2*t),
        ((xmin+xmax)/2, ymin-t/2, width, t),
        ((xmin+xmax)/2, ymax+t/2, width, t),
    ]
    blocks.extend((b["x"], b["y"], b["w"], b["h"]) for b in world["obstacles"])
    for i, (x, y, w, h) in enumerate(blocks):
        ET.SubElement(scene, "geom", name=f"barrier_{i}", type="box",
                      pos=_vec(x, y, .18), size=_vec(w/2, h/2, .18),
                      rgba=".36 .41 .46 1", friction=".65 .002 .0001")


def _model_xml(world: dict, scale: float) -> str:
    root = ET.Element("mujoco", model="simtrail_rover")
    ET.SubElement(root, "compiler", angle="radian")
    ET.SubElement(root, "option", timestep="0.002", integrator="implicitfast")
    scene = ET.SubElement(root, "worldbody")
    add_arena(scene, world)
    s = scale
    wheel_radius = .052*s
    base_z = .077*s
    x0, y0 = world["start"]
    body = ET.SubElement(scene, "body", name="chassis", pos=_vec(x0, y0, base_z))
    ET.SubElement(body, "freejoint")
    ET.SubElement(body, "geom", name="shell", type="box", size=_vec(.106*s, .056*s, .028*s),
                  mass=str(.75*s**3), rgba=".86 .35 .17 1")
    # Low-friction supports at the ends keep the robot level, without
    # imposing any kinematic constraint on its pose.
    for i, dx in enumerate([-.087, .087]):
        ET.SubElement(body, "geom", name=f"skid_{i}", type="sphere",
                      pos=_vec(dx*s, 0, -.061*s), size=_vec(.016*s),
                      mass=str(.012*s**3), friction=".01 .001 .0001", priority="1")
    actuators = ET.SubElement(root, "actuator")
    for name, sign in [("left", 1), ("right", -1)]:
        wheel = ET.SubElement(body, "body", name=name,
                              pos=_vec(0, sign*.081*s, wheel_radius-base_z))
        ET.SubElement(wheel, "joint", name=name, type="hinge", axis="0 1 0",
                      damping=".00015", armature=".00008")
        ET.SubElement(wheel, "geom", name=f"{name}_tire", type="cylinder",
                      quat=".7071067812 .7071067812 0 0",
                      size=_vec(wheel_radius, .013*s), mass=str(.072*s**3),
                      friction="1.0 .002 .0001", rgba=".18 .20 .21 1")
        ET.SubElement(actuators, "velocity", name=f"drive_{name}", joint=name,
                      kv=str(.085*s**3), forcerange=_vec(-.52*s**3, .52*s**3),
                      ctrllimited="true", ctrlrange="-40 40")
    return ET.tostring(root, encoding="unicode")


class Rover:
    """Positive forward commands follow body +X, positive yaw turns left."""

    dt = 0.02

    def __init__(self, world: dict, profile: str = "compact"):
        if profile not in PROFILES:
            raise ValueError(f"unsupported rover profile: {profile}")
        dims = PROFILES[profile]
        self.radius = dims.radius
        self._axle_half = .081*dims.scale
        self._wheel_radius = .052*dims.scale
        self.model = mujoco.MjModel.from_xml_string(_model_xml(world, dims.scale))
        self.data = mujoco.MjData(self.model)
        self._obstacle_ids = {
            self.model.geom(i).id for i in range(self.model.ngeom)
            if self.model.geom(i).name.startswith("barrier_")
        }
        self._chassis = self.model.body("chassis").id
        self.collision_count = 0
        self._touching = False
        self.fallen = False
        mujoco.mj_forward(self.model, self.data)

    def pose(self) -> tuple[float, float, float]:
        # qpos has already been integrated at the end of mj_step; derived
        # body transforms still correspond to its preceding substep.
        x, y, _, qw, qx, qy, qz = self.data.qpos[:7]
        yaw = math.atan2(2 * (qw*qz + qx*qy), 1 - 2 * (qy*qy + qz*qz))
        return float(x), float(y), yaw

    def step(self, v_forward_mps: float, yaw_rate_rads: float) -> None:
        if not all(map(math.isfinite, (v_forward_mps, yaw_rate_rads))):
            raise ValueError("wheel commands must be finite")
        v = max(-.7, min(.7, v_forward_mps))
        w = max(-2.5, min(2.5, yaw_rate_rads))
        self.data.ctrl[:] = ((v-w*self._axle_half)/self._wheel_radius,
                             (v+w*self._axle_half)/self._wheel_radius)
        touched = False
        for _ in range(10):
            mujoco.mj_step(self.model, self.data)
            if not touched:
                touched = any(c.geom1 in self._obstacle_ids or c.geom2 in self._obstacle_ids
                              for c in self.data.contact)
            if self.data.xmat[self._chassis, 8] < .64:
                self.fallen = True
        if touched and not self._touching:
            self.collision_count += 1
        self._touching = touched
