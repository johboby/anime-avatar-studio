"""参数动画：关键帧时间轴、曲线插值、帧采样与 GIF/帧序列导出。

对应调研报告「姿态层记录骨骼/变形器关键帧」「一条滑杆 = 多目标曲线映射」。
不重绘图像，只按时间采样表情/姿态参数，再交给既有分层渲染器。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from . import character, registry as regmod
from . import render_png

CLIP_SCHEMA = "aas.animation/0.1"

# 曲线集合：从线性到呼吸感的正弦，全部为确定性函数
EASINGS = ("linear", "smooth", "easeIn", "easeOut", "sine", "step")


def ease(kind: str, t: float) -> float:
    t = max(0.0, min(1.0, t))
    if kind == "linear":
        return t
    if kind == "smooth":
        return t * t * (3 - 2 * t)
    if kind == "easeIn":
        return t * t * t
    if kind == "easeOut":
        return 1 - (1 - t) ** 3
    if kind == "sine":
        return 0.5 - 0.5 * math.cos(math.pi * t)
    if kind == "step":
        return 0.0 if t < 0.5 else 1.0
    raise ValueError(f"未知缓动: {kind}")


def default_clip() -> dict:
    """内置演示 clip：眨眼 + 呼吸式歪头 + 视线漂移 + 笑意起伏，2 秒 24fps 循环。"""
    return {
        "schema": CLIP_SCHEMA,
        "id": "clip_idle",
        "name": "待机循环",
        "fps": 24,
        "duration": 2.0,
        "loop": True,
        "tracks": {
            "blink": [
                {"t": 0.00, "v": 0.0, "easing": "linear"},
                {"t": 0.80, "v": 0.0, "easing": "linear"},
                {"t": 0.88, "v": 1.0, "easing": "easeOut"},
                {"t": 0.98, "v": 0.0, "easing": "easeIn"},
                {"t": 2.00, "v": 0.0, "easing": "linear"},
            ],
            "headTilt": [
                {"t": 0.0, "v": -0.18, "easing": "sine"},
                {"t": 1.0, "v": 0.18, "easing": "sine"},
                {"t": 2.0, "v": -0.18, "easing": "sine"},
            ],
            "gazeX": [
                {"t": 0.0, "v": 0.0, "easing": "smooth"},
                {"t": 0.7, "v": 0.35, "easing": "smooth"},
                {"t": 1.4, "v": -0.25, "easing": "smooth"},
                {"t": 2.0, "v": 0.0, "easing": "smooth"},
            ],
            "smile": [
                {"t": 0.0, "v": 0.45, "easing": "sine"},
                {"t": 1.0, "v": 0.72, "easing": "sine"},
                {"t": 2.0, "v": 0.45, "easing": "sine"},
            ],
        },
    }


def validate_clip(clip: dict, reg: dict | None = None) -> list[str]:
    errs = []
    if clip.get("schema") != CLIP_SCHEMA:
        errs.append("animation schema 版本不匹配")
    if not (1 <= int(clip.get("fps", 0)) <= 120):
        errs.append("fps 需在 1..120")
    if float(clip.get("duration", 0)) <= 0:
        errs.append("duration 必须为正")
    allowed = set(regmod.DEFAULT_EXPRESSION) if reg else None
    for key, keys in (clip.get("tracks") or {}).items():
        if allowed is not None and key not in allowed:
            errs.append(f"未知参数轨道: {key}")
        if not keys:
            errs.append(f"轨道 {key} 无关键帧")
            continue
        ts = [float(k.get("t", 0)) for k in keys]
        if ts != sorted(ts):
            errs.append(f"轨道 {key} 关键帧未按时间排序")
        if ts[0] < 0 or ts[-1] > float(clip["duration"]) + 1e-6:
            errs.append(f"轨道 {key} 关键帧时间越出 duration")
        for k in keys:
            if k.get("easing", "linear") not in EASINGS:
                errs.append(f"轨道 {key} 未知缓动 {k.get('easing')}")
    return errs


def sample(clip: dict, t: float, base: dict | None = None) -> dict:
    """在时刻 t 采样所有轨道，返回完整 expression（未设轨道取 base 默认值）。"""
    dur = float(clip["duration"])
    t = (t % dur) if clip.get("loop", True) and t > dur else min(max(t, 0.0), dur)
    expr = dict(base or regmod.DEFAULT_EXPRESSION)
    for key, keys in (clip.get("tracks") or {}).items():
        if not keys:
            continue
        keys = sorted(keys, key=lambda k: float(k.get("t", 0)))
        if t <= float(keys[0]["t"]):
            expr[key] = float(keys[0]["v"])
            continue
        if t >= float(keys[-1]["t"]):
            expr[key] = float(keys[-1]["v"])
            continue
        for i in range(len(keys) - 1):
            a, b = keys[i], keys[i + 1]
            ta, tb = float(a["t"]), float(b["t"])
            if ta <= t <= tb:
                u = (t - ta) / (tb - ta) if tb > ta else 0.0
                e = ease(a.get("easing", "linear"), u)
                expr[key] = float(a["v"]) + (float(b["v"]) - float(a["v"])) * e
                break
    return expr


def frame_count(clip: dict) -> int:
    return max(1, round(float(clip["duration"]) * int(clip["fps"])))


def render_frames(reg: dict, ch: dict, clip: dict, scale: float = 1.0):
    """按 clip 采样并逐帧分层渲染；返回 [(t, expression, PIL.Image)]。"""
    fps = int(clip["fps"])
    frames = []
    for i in range(frame_count(clip)):
        t = i / fps
        expr = sample(clip, t, ch["expression"])
        c = character.with_expression(ch, **expr)
        img = render_png.composite(render_png.render_layers(reg, c))
        if scale != 1.0:
            w, h = img.size
            img = img.resize((round(w * scale), round(h * scale)), render_png.Image.LANCZOS)
        frames.append((round(t, 4), expr, img))
    return frames


def export_animation(reg: dict, ch: dict, clip: dict, outdir: str | Path,
                     gif: bool = True, frames: bool = False, scale: float = 1.0) -> dict:
    """导出：动画 JSON + GIF + 可选帧序列 + 首帧 PNG。"""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    errs = validate_clip(clip, reg)
    if errs:
        raise ValueError("clip 校验失败: " + "; ".join(errs))
    fr = render_frames(reg, ch, clip, scale)
    out = {"frames": len(fr), "fps": int(clip["fps"]), "duration": float(clip["duration"])}

    p = outdir / f"{ch['id']}_{clip['id']}.json"
    p.write_text(json.dumps(clip, ensure_ascii=False, indent=2), encoding="utf-8")
    out["clip"] = str(p)

    p = outdir / f"{ch['id']}_{clip['id']}_frame0.png"
    fr[0][2].save(p)
    out["frame0"] = str(p)

    if gif:
        p = outdir / f"{ch['id']}_{clip['id']}.gif"
        imgs = [f[2] for f in fr]
        imgs[0].save(p, save_all=True, append_images=imgs[1:],
                     duration=round(1000 / int(clip["fps"])), loop=0, optimize=False)
        out["gif"] = str(p)
    if frames:
        d = outdir / "frames"
        d.mkdir(exist_ok=True)
        for i, (_, _, img) in enumerate(fr):
            img.save(d / f"frame_{i:03d}.png")
        out["framesDir"] = str(d)
    return out
