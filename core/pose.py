"""姿态预设与参数曲线：把「一条滑杆 = 一组变换的命名映射表」扩成曲线驱动。

对应报告扩展点「把 morph 映射表扩成曲线插值，对应捏脸系统的多骨骼曲线驱动」。
曲线作用于**参数层**（参数 → 参数的分段映射），不改 core/shapes.py 的图元变换语义，
因此既有几何指纹与跨运行时一致性不受影响。
"""
from __future__ import annotations

import math

from . import registry as regmod, shapes
from .animation import ease

# 参数层与图元层共用同一组插值与同一份分段曲线求值
CURVE_INTERPS = shapes.CURVE_INTERPS

POSE_PRESETS = {
    "neutral": {"name": "中性", "values": {"blink": 0.0, "gazeX": 0.0, "gazeY": 0.0,
                                          "smile": 0.5, "browRaise": 0.0, "headTilt": 0.0}},
    "happy": {"name": "开心", "values": {"blink": 0.15, "gazeX": 0.1, "gazeY": -0.1,
                                        "smile": 0.95, "browRaise": 0.45, "headTilt": 0.18}},
    "surprised": {"name": "惊讶", "values": {"blink": 0.0, "gazeX": 0.0, "gazeY": -0.2,
                                            "smile": 0.1, "browRaise": 1.0, "headTilt": -0.12}},
    "sleepy": {"name": "困倦", "values": {"blink": 0.8, "gazeX": -0.15, "gazeY": 0.25,
                                         "smile": 0.25, "browRaise": 0.0, "headTilt": 0.35}},
    "sidelong": {"name": "侧望", "values": {"blink": 0.1, "gazeX": 0.85, "gazeY": 0.1,
                                           "smile": 0.6, "browRaise": 0.2, "headTilt": -0.25}},
}
def pose_curve_value(stops: list, t: float, interp: str = "smooth") -> float:
    """分段参数曲线：与 shapes.curve_value 同一份语义，空停靠点时返回 0。"""
    if not stops:
        return 0.0
    return shapes.curve_value(stops, t, interp)


def blend_presets(frm: dict, to_name: str, t: float, interp: str = "smooth") -> dict:
    """从当前姿态向命名预设平滑过渡；强度 t 走缓动曲线。"""
    target = POSE_PRESETS.get(to_name)
    if target is None:
        return dict(frm)
    out = dict(frm)
    w = ease(interp, max(0.0, min(1.0, t)))
    for k, v in target["values"].items():
        base = float(frm.get(k, 0) or 0)
        out[k] = base + (v - base) * w
    return out


def validate_pose(preset: str | None = None, curve: dict | None = None) -> list[str]:
    errs = []
    if preset and preset not in POSE_PRESETS:
        errs.append(f"未知姿态预设: {preset}")
    if curve:
        stops = curve.get("stops")
        if not stops or len(stops) < 2:
            errs.append("曲线至少需 2 个停靠点")
        else:
            ts = [float(s[0]) for s in stops]
            if ts != sorted(ts):
                errs.append("曲线停靠点未按 t 排序")
        if curve.get("interp") and curve["interp"] not in CURVE_INTERPS:
            errs.append(f'未知曲线插值: {curve["interp"]}')
    return errs


def pose_snapshot(reg: dict, ch: dict, preset: str, t: float = 1.0,
                  interp: str = "smooth") -> dict:
    """输出可复现的姿态变换记录（参数层曲线驱动，非图像重绘）。"""
    frm = dict(ch.get("expression", regmod.DEFAULT_EXPRESSION))
    to = blend_presets(frm, preset, t, interp)
    return {
        "schema": "aas.pose/0.1", "preset": preset, "strength": t, "interp": interp,
        "from": frm, "to": {k: round(v, 6) for k, v in to.items()},
        "delta": {k: round(to[k] - float(frm.get(k, 0) or 0), 6) for k in to},
        "parameterCount": len(to),
    }
