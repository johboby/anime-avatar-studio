"""矢量图元 DSL 的几何变换与颜色解析。

一份部件定义（JSON 图元）同时驱动 PNG 光栅渲染与 SVG 矢量导出，
这是「资产系统是唯一事实来源」的最小实现。
"""
from __future__ import annotations

import copy
import math

# 参数值域：0..1 用于比例型，[-1, 1] 用于方向型
RANGE_01 = {"blink", "smile", "browRaise", "mouthOpen"}
RANGE_SIGNED = {"gazeX", "gazeY", "headTilt"}


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def resolve_color(value, colors: dict):
    """把 '$slot' 色槽引用解析成具体颜色；'none' 返回 None。"""
    if value is None or value == "none":
        return None
    if isinstance(value, str) and value.startswith("$"):
        key = value[1:]
        if key not in colors:
            raise KeyError(f"未定义的色槽: {key}")
        return colors[key]
    return value


def _transform_point(p, fn):
    return [fn(p[0], p[1])[0], fn(p[0], p[1])[1]]


def _affine(shape: dict, fn):
    """对 shape 的 points / bbox 施加任意点变换函数 fn(x,y)->(x,y)。"""
    out = copy.deepcopy(shape)
    if "points" in out:
        out["points"] = [[*fn(x, y)] for x, y in out["points"]]
    if "bbox" in out:
        x1, y1, x2, y2 = out["bbox"]
        pts = [fn(x, y) for x, y in [(x1, y1), (x2, y1), (x1, y2), (x2, y2)]]
        out["bbox"] = [min(p[0] for p in pts), min(p[1] for p in pts),
                       max(p[0] for p in pts), max(p[1] for p in pts)]
    return out


def _lerp(pair, t: float) -> float:
    a, b = pair
    return a + (b - a) * t


CURVE_INTERPS = ("linear", "smooth", "easeIn", "easeOut", "sine")


def curve_value(stops: list, t: float, interp: str = "smooth") -> float:
    """分段参数曲线：一组 [t, v] 停靠点，段内按缓动插值，段外钳制。

    用于图元 morph 的「参数 → 变换强度」映射；与 core/pose.py 的
    pose_curve_value 共用同一份语义，保证参数层与图元层曲线一致。
    """
    if not stops:
        return t
    pts = sorted(([float(a), float(b)] for a, b in stops), key=lambda p: p[0])
    if t <= pts[0][0]:
        return pts[0][1]
    if t >= pts[-1][0]:
        return pts[-1][1]
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        if a[0] <= t <= b[0]:
            u = (t - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0.0
            return a[1] + (b[1] - a[1]) * _ease(interp, u)
    return pts[-1][1]


def _ease(kind: str, t: float) -> float:
    t = clamp(t, 0.0, 1.0)
    if kind == "smooth":
        return t * t * (3 - 2 * t)
    if kind == "easeIn":
        return t ** 3
    if kind == "easeOut":
        return 1 - (1 - t) ** 3
    if kind == "sine":
        return 0.5 - 0.5 * math.cos(math.pi * t)
    return t


def _param_t(param: str, expression: dict) -> float:
    v = float(expression.get(param, 0.0))
    if param in RANGE_01:
        return clamp(v, 0.0, 1.0)
    if param in RANGE_SIGNED:
        return clamp(v, -1.0, 1.0)
    return clamp(v, 0.0, 1.0)


def morph_t(shape: dict, expression: dict) -> float:
    """图元层的曲线驱动：参数归一化 → 可选分段曲线 → 变换强度 t。

    - 无 curve 时与旧版 `_param_t` 完全一致（signed 参数仍返回 [-1,1]）
    - 有 curve 时先把参数归一化到 [0,1]（signed 用 (v+1)/2），
      再经 `curve` 的 stops/interp 得到强度，使「一条滑杆 = 多目标曲线映射」落到图元级
    """
    morph = shape.get("morph") or {}
    param = morph.get("param", "")
    v = float(expression.get(param, 0.0))
    if param in RANGE_01:
        raw = clamp(v, 0.0, 1.0)
    elif param in RANGE_SIGNED:
        raw = clamp(v, -1.0, 1.0)
    else:
        raw = clamp(v, 0.0, 1.0)
    curve = morph.get("curve")
    if not curve:
        return raw
    u = (raw + 1.0) / 2.0 if param in RANGE_SIGNED else raw
    return curve_value(curve.get("stops", []), u, curve.get("interp", "smooth"))


def validate_morph_curve(shape: dict) -> list[str]:
    """图元 morph 曲线的资产入库闸门。"""
    curve = (shape.get("morph") or {}).get("curve")
    if not curve:
        return []
    errs = []
    stops = curve.get("stops")
    if not stops or len(stops) < 2:
        errs.append("curve 至少需 2 个停靠点")
    else:
        ts = [float(s[0]) for s in stops]
        if ts != sorted(ts):
            errs.append("curve 停靠点未按 t 排序")
        if ts[0] < 0 or ts[-1] > 1:
            errs.append("curve 停靠点 t 需在 [0,1]")
        for s in stops:
            if not (0.0 <= float(s[1]) <= 1.0):
                errs.append("curve 强度 v 需在 [0,1]")
    if curve.get("interp", "smooth") not in CURVE_INTERPS:
        errs.append(f'未知曲线插值: {curve.get("interp")}')
    return errs


def apply_morph(shape: dict, expression: dict) -> dict:
    """应用「滑杆 → 多目标变换」映射表。

    一条滑杆可同时驱动多个图元；每个图元可声明自己的 morph 映射，
    并可用 chained: ["gaze"] 叠加视线位移。对应竞品拆解中
    「一条滑杆 = 一组变换的命名映射表」的数据结构。
    """
    out = copy.deepcopy(shape)
    morph = shape.get("morph")
    if morph:
        t = morph_t(shape, expression)
        kind = morph.get("kind", "translate")
        if kind == "scale":
            ax, ay = morph.get("anchor", [256, 256])
            sx = _lerp(morph.get("sx", [1, 1]), t)
            sy = _lerp(morph.get("sy", [1, 1]), t)
            out = _affine(out, lambda x, y: (ax + (x - ax) * sx, ay + (y - ay) * sy))
        elif kind == "translate":
            dx = morph.get("dx", 0) * t
            dy = morph.get("dy", 0) * t
            out = _affine(out, lambda x, y: (x + dx, y + dy))
        elif kind == "rotate":
            ax, ay = morph.get("anchor", [256, 256])
            rad = math.radians(morph.get("deg", 0) * t)
            cos, sin = math.cos(rad), math.sin(rad)
            out = _affine(out, lambda x, y: (ax + (x - ax) * cos - (y - ay) * sin,
                                             ay + (x - ax) * sin + (y - ay) * cos))
    if "gaze" in shape.get("chained", []):
        dx = _param_t("gazeX", expression) * 7
        dy = _param_t("gazeY", expression) * 4
        if dx or dy:
            out = _affine(out, lambda x, y: (x + dx, y + dy))
    # 全局头部倾斜：对所有部件生效（演示「参数影响多部件」）
    tilt = _param_t("headTilt", expression)
    if tilt:
        ax, ay = 256, 380
        rad = math.radians(6 * tilt)
        cos, sin = math.cos(rad), math.sin(rad)
        out = _affine(out, lambda x, y: (ax + (x - ax) * cos - (y - ay) * sin,
                                         ay + (x - ax) * sin + (y - ay) * cos))
    out.pop("morph", None)
    out.pop("chained", None)
    return out


def shape_bounds(shape: dict):
    """返回图元包围盒，供锚点/越界评测使用。"""
    if "bbox" in shape:
        return tuple(shape["bbox"])
    pts = shape.get("points", [])
    if not pts:
        return None
    return (min(p[0] for p in pts), min(p[1] for p in pts),
            max(p[0] for p in pts), max(p[1] for p in pts))
