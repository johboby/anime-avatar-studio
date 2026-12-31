"""音素时间轴 → 参数动画 clip：把「音频驱动口型」做成可接入接口。

**边界**：不做语音识别、不解码音频文件、不调用任何模型。输入是**外部已对齐**的
音素/口型时间轴（`aas.viseme/0.1`），输出是既有 `aas.animation/0.1` clip，
因此动画播放、GIF/APNG 导出、跨运行时校验全部复用，不产生新区域。

v0.9 起参数集加入 `mouthOpen`（0..1）：口型由 smile / browRaise / mouthOpen 三轨共同表达。
**参数只是驱动信号**：必须由带 `morph.param = "mouthOpen"` 的资产图元承接才有张嘴视觉，
`examples/packs/pack_mouth_studio.json` 提供最低限度的演示部件。
"""
from __future__ import annotations

import json
from pathlib import Path

from . import animation, registry as regmod

SCHEMA = "aas.viseme/0.1"

# 口型 → 相对基线的参数目标（尺度 0..1，会被 level 缩放）
VISEME_SHAPES = {
    "sil": {"smile": 0.00, "browRaise": 0.00, "mouthOpen": 0.00},
    "A": {"smile": 0.85, "browRaise": 0.30, "mouthOpen": 1.00},
    "E": {"smile": 0.70, "browRaise": 0.10, "mouthOpen": 0.65},
    "I": {"smile": 0.45, "browRaise": 0.20, "mouthOpen": 0.30},
    "O": {"smile": 0.25, "browRaise": 0.45, "mouthOpen": 0.85},
    "U": {"smile": 0.10, "browRaise": 0.35, "mouthOpen": 0.55},
    "M": {"smile": 0.00, "browRaise": 0.00, "mouthOpen": 0.00},
    "F": {"smile": 0.30, "browRaise": 0.05, "mouthOpen": 0.15},
}
PARAM_KEYS = ("smile", "browRaise", "mouthOpen")


def validate_viseme(tl: dict) -> list[str]:
    errs = []
    if tl.get("schema") != SCHEMA:
        errs.append("viseme schema 版本不匹配")
    if not (1 <= int(tl.get("fps", 0) or 0) <= 120):
        errs.append("fps 需在 1..120")
    if float(tl.get("duration", 0) or 0) <= 0:
        errs.append("duration 必须为正")
    events = tl.get("events")
    if not events or not isinstance(events, list):
        errs.append("events 不能为空")
        return errs
    prev = -1.0
    for i, e in enumerate(events):
        t = float(e.get("t", -1))
        if t < 0 or t > float(tl["duration"]):
            errs.append(f"事件 {i} t 超出 [0,duration]")
        if t < prev:
            errs.append(f"事件 {i} t 未按时间排序")
        prev = t
        if e.get("shape") not in VISEME_SHAPES:
            errs.append(f'事件 {i} 未知口型 {e.get("shape")}')
        lv = e.get("level", 1.0)
        if not isinstance(lv, (int, float)) or not (0.0 <= float(lv) <= 1.0):
            errs.append(f"事件 {i} level 需在 [0,1]")
    return errs


def to_clip(tl: dict, base: dict | None = None, clip_id: str = "clip_viseme") -> dict:
    """把音素事件展开成参数轨道关键帧（确定性、无随机、无模型）。

    每个事件在 t 处放一个关键帧；相邻口型之间用 smooth 缓动过渡，
    末帧补到 duration 并回到 sil，保证循环播放不跳变。
    """
    errs = validate_viseme(tl)
    if errs:
        raise ValueError("音素时间轴校验失败: " + "; ".join(errs))
    b = dict(regmod.DEFAULT_EXPRESSION)
    if base:
        b.update(base)
    fps = int(tl["fps"])
    dur = float(tl["duration"])
    tracks = {k: [] for k in PARAM_KEYS}
    t0 = 0.0

    def push(t: float, shape: str, level: float, easing: str = "smooth"):
        sh = VISEME_SHAPES[shape]
        lv = float(level)
        for k in PARAM_KEYS:
            # level=0 保持角色基线，level=1 完全采用口型目标；语义即「口型强度」
            v = float(b.get(k, 0)) * (1 - lv) + sh[k] * lv
            tracks[k].append({"t": round(t, 6), "v": round(max(0.0, min(1.0, v)), 6),
                              "easing": easing})

    push(0.0, "sil", 1.0, "linear")
    for e in tl["events"]:
        push(float(e["t"]), e["shape"], float(e.get("level", 1.0)))
        t0 = float(e["t"])
    if dur > t0:
        push(dur, "sil", 1.0, "smooth")
    clip = {
        "schema": animation.CLIP_SCHEMA,
        "id": clip_id,
        "name": tl.get("name", "音素口型轨"),
        "fps": fps,
        "duration": dur,
        "loop": bool(tl.get("loop", True)),
        "tracks": tracks,
        "visemeSource": {"schema": SCHEMA, "eventCount": len(tl["events"]),
                         "shapes": sorted({e["shape"] for e in tl["events"]})},
    }
    return clip


def demo_timeline() -> dict:
    """2 秒演示音素轨（外部对齐结果的示意，非任何真实语音识别产物）。"""
    return {
        "schema": SCHEMA, "name": "演示音素轨", "fps": 24, "duration": 2.0, "loop": True,
        "note": "音素时间轴由外部对齐工具产生；本文件仅为格式示意，非语音识别结果",
        "events": [
            {"t": 0.00, "shape": "sil", "level": 1.0},
            {"t": 0.16, "shape": "M", "level": 0.8},
            {"t": 0.32, "shape": "A", "level": 1.0},
            {"t": 0.58, "shape": "I", "level": 0.9},
            {"t": 0.82, "shape": "O", "level": 1.0},
            {"t": 1.10, "shape": "U", "level": 0.7},
            {"t": 1.34, "shape": "E", "level": 1.0},
            {"t": 1.58, "shape": "F", "level": 0.8},
            {"t": 1.82, "shape": "sil", "level": 1.0},
        ],
    }


if __name__ == "__main__":
    import sys
    p = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    tl = json.loads(p.read_text(encoding="utf-8")) if p else demo_timeline()
    print(json.dumps(to_clip(tl), ensure_ascii=False, indent=2))
