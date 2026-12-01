"""Offline evaluation of independently posed Open Duck Mini V2 fixture observations.

This module classifies a capture. It never communicates with a device.
"""

import hashlib
import json
import math
from datetime import datetime
from statistics import fmean


PROFILE = "open-duck-mini-v2-fixture/1"
INPUT_SCHEMA = "simtrail.inspection-input/1"
REPORT_SCHEMA = "simtrail.inspection-report/1"
RULE_VERSION = "inspection/1.0"
JOINT_NAMES = tuple(
    [f"left_{j}" for j in ("hip_yaw", "hip_roll", "hip_pitch", "knee", "ankle")]
    + ["neck_pitch", "head_pitch", "head_yaw", "head_roll"]
    + [f"right_{j}" for j in ("hip_yaw", "hip_roll", "hip_pitch", "knee", "ankle")]
)
JOINT_POSES = {"zero": 0.0, "positive": 12.0, "negative": -12.0}
IMU_POSES = {"level": (0, 0, 1), "nose_up": (1, 0, 0), "left_up": (0, 1, 0)}
FOOT_STATES = {
    "free": (False, False),
    "left": (True, False),
    "right": (False, True),
    "both": (True, True),
}
POSE_ERROR = 3.0
ANGLE_SPREAD = 2.0
GRAVITY = 9.81
GRAVITY_ERROR = 0.75
IMU_DIRECTION_ERROR = 10.0
IMU_VARIATION = 0.6
MIN_MS, MAX_MS, EDGE_MS, GAP_MS = 200, 2000, 50, 150
MAX_CAPTURE_MS = 4 * 60 * 60 * 1000
STATUSES = ("PASS", "FAIL", "INCONCLUSIVE")
METADATA = (
    "unit_id",
    "run_id",
    "firmware",
    "fixture_id",
    "recorded_at",
    "source",
    "profile",
    "duration_ms",
)


def recipe():
    """Return the built-in recipe, suitable for a capture writer or audit record."""
    return {
        "profile": PROFILE,
        "rule_version": RULE_VERSION,
        "qualification": "engineering-pilot",
        "joint_names": list(JOINT_NAMES),
        "joint_fixture_deg": dict(JOINT_POSES),
        "joint_error_deg": POSE_ERROR,
        "joint_max_span_deg": ANGLE_SPREAD,
        "imu_body_axes": "+X forward, +Y left, +Z up",
        "imu_static_specific_force_unit_vectors": {
            k: list(v) for k, v in IMU_POSES.items()
        },
        "gravity_mps2": GRAVITY,
        "gravity_error_mps2": GRAVITY_ERROR,
        "imu_direction_error_deg": IMU_DIRECTION_ERROR,
        "imu_max_sample_deviation_mps2": IMU_VARIATION,
        "foot_contact_left_right": {k: list(v) for k, v in FOOT_STATES.items()},
        "window_ms": [MIN_MS, MAX_MS],
        "capture_max_ms": MAX_CAPTURE_MS,
        "max_gap_ms": GAP_MS,
        "edge_coverage_ms": EDGE_MS,
        "minimum_samples": 3,
    }


def _digest(value):
    content = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(content.encode()).hexdigest()


def _number(x):
    return type(x) in (float, int) and abs(x) <= 1e9 and math.isfinite(x)


def _label(x):
    return (
        isinstance(x, str) and x == x.strip() and 1 <= len(x) <= 160 and x.isprintable()
    )


def _aware_time(value):
    if not _label(value):
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return "T" in value and parsed.tzinfo is not None
    except ValueError:
        return False


def _row(
    channel,
    ident,
    label,
    state,
    code,
    reason,
    expected,
    measured,
    action,
    evidence=None,
):
    return {
        "id": f"{channel}.{ident}",
        "category": channel,
        "label": label,
        "status": state,
        "code": code,
        "reason": reason,
        "expected": expected,
        "measured": measured,
        "action": action,
        "evidence": evidence or {},
    }


class _EvidenceError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _window(capture, window, phase):
    if window is None:
        raise _EvidenceError("missing_evidence", f"缺少 {phase} 工位的读数")
    if not isinstance(window, dict):
        raise _EvidenceError("invalid_evidence", f"{phase} 数据结构无效")
    if (
        window.get("fixture_confirmed") is not True
        or window.get("run_id") != capture["run_id"]
    ):
        raise _EvidenceError(
            "invalid_evidence", f"{phase} 未确认独立治具姿态，或采集批次不一致"
        )
    start, end = window.get("start_ms"), window.get("end_ms")
    if not (
        type(start) is int
        and type(end) is int
        and 0 <= start < end <= capture["duration_ms"]
        and MIN_MS <= end - start <= MAX_MS
    ):
        raise _EvidenceError(
            "invalid_evidence", f"{phase} 窗口越界或持续时间不符合要求"
        )
    pairs = window.get("samples")
    if not isinstance(pairs, list) or len(pairs) < 3:
        raise _EvidenceError("missing_evidence", f"{phase} 连续采样不足")
    previous = None
    values = []
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2:
            raise _EvidenceError("invalid_evidence", f"{phase} 样本无效")
        t, value = pair
        if (
            type(t) is not int
            or not start <= t <= end
            or (previous is None and t - start > EDGE_MS)
            or (previous is not None and not 0 < t - previous <= GAP_MS)
        ):
            raise _EvidenceError(
                "invalid_evidence", f"{phase} 时间戳过期、重复、倒序或采样中断"
            )
        previous = t
        values.append(value)
    if end - previous > EDGE_MS:
        raise _EvidenceError("invalid_evidence", f"{phase} 缺少窗口末段读数")
    return values


def _overlaps(phases, keys):
    intervals = []
    for key in keys:
        w = phases.get(key)
        if (
            isinstance(w, dict)
            and type(w.get("start_ms")) is int
            and type(w.get("end_ms")) is int
        ):
            intervals.append((w["start_ms"], w["end_ms"], key))
    return {
        k
        for a, b, k in intervals
        if any(k != l and a <= d and c <= b for c, d, l in intervals)
    }


def _joint(capture, name, stages):
    expected = "独立治具 0°、+12°、−12°，姿态及有向位移误差均 ≤3°"
    label = name

    def result(state, code, reason, measured, action, evidence=None):
        return _row(
            "joint",
            name,
            label,
            state,
            code,
            reason,
            expected,
            measured,
            action,
            evidence,
        )

    means = {}
    try:
        if not isinstance(stages, dict):
            raise _EvidenceError("missing_evidence", "缺少关节三个治具姿态的采集")
        if set(stages) - JOINT_POSES.keys() or _overlaps(stages, JOINT_POSES):
            raise _EvidenceError(
                "invalid_evidence", "关节治具姿态未知或不同姿态窗口重叠"
            )
        for phase in JOINT_POSES:
            values = _window(capture, stages.get(phase), phase)
            if not all(_number(v) for v in values):
                raise _EvidenceError(
                    "invalid_evidence", f"{phase} 缺少有效的逻辑关节角（度）"
                )
            if max(values) - min(values) > ANGLE_SPREAD:
                raise _EvidenceError(
                    "unstable_evidence", f"{phase} 未保持静止，关节读数变化超过 2°"
                )
            means[phase] = fmean(values)
    except _EvidenceError as e:
        return result(
            "INCONCLUSIVE",
            e.code,
            str(e),
            "证据不足",
            "核对舵机对应关系和独立治具位置，重新采集三个静止窗口。",
        )
    pos, neg = means["positive"] - means["zero"], means["negative"] - means["zero"]
    measured = " / ".join(f"{a:.2f}°" for a in means.values())
    evidence = {"pose_deg": means, "positive_delta_deg": pos, "negative_delta_deg": neg}
    if pos < -POSE_ERROR or neg > POSE_ERROR:
        return result(
            "FAIL",
            "joint_direction",
            "至少一个实测位移与治具方向相反",
            measured,
            "核对左右侧、舵机编号、正方向和角度转换。修正后重新采集三个姿态。",
            evidence,
        )
    if (
        abs(pos - JOINT_POSES["positive"]) > POSE_ERROR
        or abs(neg - JOINT_POSES["negative"]) > POSE_ERROR
    ):
        return result(
            "FAIL",
            "joint_travel",
            "实测有向位移偏离治具参考行程",
            measured,
            "检查标记对齐、反馈通道及角度换算。按厂商方法复核后重测。",
            evidence,
        )
    if abs(means["zero"]) > POSE_ERROR:
        return result(
            "FAIL",
            "joint_offset",
            "独立机械零位的读数偏离参考值",
            measured,
            "先检查治具对齐和舵盘安装。按机型说明核对零位参数，再做相同三姿态复测。",
            evidence,
        )
    if any(abs(means[k] - v) > POSE_ERROR for k, v in JOINT_POSES.items()):
        return result(
            "FAIL",
            "joint_position",
            "至少一个参考姿态超出允许误差",
            measured,
            "检查参考角与传动间隙，重新对齐治具后复测。",
            evidence,
        )
    return result(
        "PASS",
        "pass",
        "三点位置及局部方向、行程符合试验配方",
        measured,
        "保存本次测量作为复测对照。",
        evidence,
    )


def _imu(capture, phase, window, overlap):
    axis = IMU_POSES[phase]
    expected = f"静止比力沿 {axis}，约 9.81 m/s²，方向偏差 ≤10°"

    def result(state, code, reason, measured, action, evidence=None):
        return _row(
            "imu",
            phase,
            phase,
            state,
            code,
            reason,
            expected,
            measured,
            action,
            evidence,
        )

    try:
        if overlap:
            raise _EvidenceError("invalid_evidence", "不同 IMU 治具姿态使用了重叠窗口")
        values = _window(capture, window, phase)
        if any(
            not isinstance(v, list) or len(v) != 3 or not all(map(_number, v))
            for v in values
        ):
            raise _EvidenceError(
                "invalid_evidence", "需要三轴机体坐标系静止比力，单位 m/s²"
            )
        avg = [fmean(v[i] for v in values) for i in range(3)]
        g = math.hypot(*avg)
        if (
            abs(g - GRAVITY) > GRAVITY_ERROR
            or max(math.dist(v, avg) for v in values) > IMU_VARIATION
        ):
            raise _EvidenceError(
                "unstable_evidence",
                f"平均比力幅值 {g:.2f} m/s²，幅值或静止性不足以判断安装方向",
            )
    except _EvidenceError as e:
        return result(
            "INCONCLUSIVE",
            e.code,
            str(e),
            "证据不足",
            "确认使用含重力响应的机体坐标读数，让规定轴朝上并静置后重采。",
        )
    ratio = sum(a * b for a, b in zip(avg, axis)) / g
    angle = math.degrees(math.acos(min(1, max(-1, ratio))))
    evidence = {"mean_mps2": avg, "magnitude_mps2": g, "angular_error_deg": angle}
    measured = f"{' / '.join(f'{v:.2f}' for v in avg)} m/s²，偏差 {angle:.1f}°"
    if angle > IMU_DIRECTION_ERROR:
        return result(
            "FAIL",
            "imu_orientation",
            "实测比力方向与治具参考方向不符",
            measured,
            "检查治具方向、IMU 安装和轴映射。修正后复测全部三姿态。",
            evidence,
        )
    return result(
        "PASS",
        "pass",
        "该姿态下的机体轴映射符合配方",
        measured,
        "保存本次测量作为对照。",
        evidence,
    )


def _foot(capture, phase, window, overlap):
    reference = list(FOOT_STATES[phase])
    expected = f"左脚 {'接触' if reference[0] else '释放'}，右脚 {'接触' if reference[1] else '释放'}"

    def result(state, code, reason, measured, action, evidence=None):
        return _row(
            "foot",
            phase,
            phase,
            state,
            code,
            reason,
            expected,
            measured,
            action,
            evidence,
        )

    try:
        if overlap:
            raise _EvidenceError("invalid_evidence", "不同足底治具状态使用了重叠窗口")
        values = _window(capture, window, phase)
        if any(
            not isinstance(v, list)
            or len(v) != 2
            or any(type(b) is not bool for b in v)
            for v in values
        ):
            raise _EvidenceError(
                "invalid_evidence", "需要已按接触极性归一的左右两个布尔读数"
            )
    except _EvidenceError as e:
        return result(
            "INCONCLUSIVE",
            e.code,
            str(e),
            "证据不足",
            "确认左右通道和接触极性后，重新采集四种稳定状态。",
        )
    seen = sorted(set(map(tuple, values)))
    evidence = {"expected": reference, "observed": [list(v) for v in seen]}
    measured = "、".join("/".join("接触" if b else "释放" for b in v) for v in seen)
    if len(seen) > 1:
        return result(
            "INCONCLUSIVE",
            "unstable_evidence",
            "静止采样窗口内开关状态不稳定",
            measured,
            "检查治具加载、开关或接线抖动，待状态稳定后复测。",
            evidence,
        )
    if list(seen[0]) != reference:
        return result(
            "FAIL",
            "switch_mismatch",
            "开关持续报告了与治具不同的状态",
            measured,
            "检查左/右插接、极性和开关弹片。依次重测释放、左、右、双脚。",
            evidence,
        )
    return result(
        "PASS",
        "pass",
        "整个窗口的接触状态符合治具状态",
        measured,
        "保存本次测量作为对照。",
        evidence,
    )


def evaluate(capture):
    """Evaluate a JSON-compatible record without modifying it or reading the clock."""
    data = capture if isinstance(capture, dict) else {}
    checks = []
    report = {
        key: data.get(key) if _label(data.get(key)) else None
        for key in METADATA
        if key != "duration_ms"
    }
    duration = data.get("duration_ms")
    report["disposition"] = "shadow_only"
    report["duration_ms"] = (
        duration if type(duration) is int and 0 <= duration <= MAX_CAPTURE_MS else None
    )
    for key in ("hardware_revision", "fixture_revision"):
        if key in data:
            report[key] = data[key] if _label(data[key]) else None
    report.update(
        schema=REPORT_SCHEMA, rule_version=RULE_VERSION, recipe_sha256=_digest(recipe())
    )
    try:
        report["input_sha256"] = _digest(capture)
    except (ValueError, TypeError, OverflowError):
        report["input_sha256"] = None

    def block(code, reason):
        checks.append(
            _row(
                "capture",
                "validation",
                "采集与治具信息",
                "INCONCLUSIVE",
                code,
                reason,
                INPUT_SCHEMA + " · " + PROFILE,
                "证据不足",
                "选择支持的机型配方，核对序列号、固件及治具，重新导出有时间戳的采集。",
            )
        )

    if data.get("schema") != INPUT_SCHEMA or data.get("profile") != PROFILE:
        block("unsupported_profile", "输入版本或机型配置不受本配方支持")
    elif (
        not report["input_sha256"]
        or not all(
            _label(data.get(k)) for k in ("unit_id", "run_id", "fixture_id", "firmware")
        )
        or not _aware_time(data.get("recorded_at"))
        or data.get("source") not in ("synthetic", "hardware")
        or any(
            k in data and not _label(data[k])
            for k in ("hardware_revision", "fixture_revision")
        )
        or type(data.get("duration_ms")) is not int
        or not 0 < data["duration_ms"] <= MAX_CAPTURE_MS
    ):
        block("capture_metadata", "缺少或无法验证本次采集的设备、固件、时间或治具信息")
    else:
        if data["source"] == "hardware" and any(
            not _label(data.get(k)) for k in ("hardware_revision", "fixture_revision")
        ):
            block(
                "capture_metadata",
                "实物记录缺少硬件或治具修订号，无法确认证据适用于这一配置",
            )
        sections = {}
        for group, wanted in (
            ("joints", JOINT_NAMES),
            ("imu", IMU_POSES),
            ("feet", FOOT_STATES),
        ):
            section = data.get(group, {})
            if not isinstance(section, dict):
                section = {}
            sections[group] = section
            if extra := set(section) - set(wanted):
                checks.append(
                    _row(
                        "capture",
                        group,
                        group,
                        "INCONCLUSIVE",
                        "unexpected_channels",
                        "采集中包含当前配方没有定义的通道或姿态",
                        "已知通道",
                        ", ".join(map(str, sorted(extra))),
                        "核对机体修订和采集字段，再选取匹配的配方。",
                    )
                )
        checks.extend(_joint(data, n, sections["joints"].get(n)) for n in JOINT_NAMES)
        for group, phases, checker in (
            ("imu", IMU_POSES, _imu),
            ("feet", FOOT_STATES, _foot),
        ):
            overlap = _overlaps(sections[group], phases)
            checks.extend(
                checker(data, k, sections[group].get(k), k in overlap) for k in phases
            )
    counts = {s: sum(c["status"] == s for c in checks) for s in STATUSES}
    report.update(
        checks=checks,
        counts=counts,
        status=next((s for s in ("FAIL", "INCONCLUSIVE") if counts[s]), "PASS"),
    )
    return report
