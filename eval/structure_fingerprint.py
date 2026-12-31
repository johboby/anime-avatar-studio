"""生成 Python 运行时结构指纹：供 Node 侧 engine.js 做双后端一致性校验。

指纹 = 每层的 g id + 烘焙后的图元几何 + 解析后的颜色，
不含像素，因此不依赖图像解码库即可跨语言比对。
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import numpy as np

import hashlib

from core import animation, character, colorize as cz, packs, pose, regions, registry as regmod
from core import render_png, render_svg, suggest, viseme
from core.shapes import apply_morph, resolve_color, shape_bounds

ROOT = Path(__file__).resolve().parent.parent


def fingerprint(reg: dict, ch: dict) -> dict:
    layers = []
    for i, meta in enumerate(regmod.flat_layers(reg, ch["parts"], ch["expression"])):
        gid = f'{meta["slotOrder"]:02d}_{meta["slot"]}_{meta["part"]}_{meta["layer"]}'
        shapes = []
        for shape in meta["shapes"]:
            s = apply_morph(shape, ch["expression"])
            b = shape_bounds(s)
            shapes.append({
                "type": s["type"],
                "bbox": [round(v, 2) for v in b] if b else None,
                "fill": resolve_color(s.get("fill"), ch["colors"]),
                "stroke": resolve_color(s.get("stroke"), ch["colors"]),
                "sw": s.get("stroke_width", 1),
                "op": s.get("opacity", 1.0),
            })
        layers.append({"gid": gid, "shapes": shapes})
    return {"seed": ch["seed"], "snapshot": ch["parameterSnapshot"],
            "character": {"parts": ch["parts"], "colors": ch["colors"], "expression": ch["expression"]},
            "layerCount": len(layers), "shapeCount": sum(len(l["shapes"]) for l in layers),
            "layers": layers,
            "svgHead": render_svg.render_svg(reg, ch).splitlines()[:3]}


def paint_case(reg: dict, ch: dict) -> dict:
    """上色侧一致性用例：线稿掩膜 + 区域面积 + 邻接关系。"""
    comp = render_png.composite(render_png.render_layers(reg, ch))
    a = regions.analyze(reg, ch, comp)
    line = np.asarray(a["lineart"].convert("L")) <= 127  # 线=1
    labels = a["labels"]
    areas = {str(rid): int((labels == rid).sum()) for rid in range(int(labels.max()) + 1)}
    return {
        "seed": ch["seed"],
        "lineB64": base64.b64encode(line.astype(np.uint8).tobytes()).decode("ascii"),
        "regionCount": int(labels.max()) + 1,
        "areas": areas,
        "regionSummary": [{"id": r["id"], "area": r["area"], "color": r["suggestedColor"]}
                          for r in a["regions"]],
        "adjacency": {str(r["id"]): regions.adjacent(a, r["id"])
                      for r in a["regions"][:12] if r["fillable"]},
        "autoStrokes": regions.auto_strokes(a),
    }


def animation_case() -> dict:
    """动画采样一致性：同一 clip 在若干时刻的参数值。"""
    clip = animation.default_clip()
    ts = [0, 0.1, 0.4, 0.8, 0.85, 0.9, 0.98, 1.0, 1.4, 1.75, 2.0, 2.3]
    return {
        "clip": clip,
        "samples": [{"t": t, "expression": animation.sample(clip, t)} for t in ts],
        "frameCount": animation.frame_count(clip),
        "easings": [{"k": k, "v": [round(animation.ease(k, u), 6) for u in (0, .25, .5, .75, 1)]}
                    for k in animation.EASINGS],
    }


def pixel_case(reg: dict, ch: dict) -> dict:
    """把 Python 合成图原始像素交给 JS Worker 分析，验证跨语言上色管线。"""
    comp = render_png.composite(render_png.render_layers(reg, ch))
    arr = np.asarray(comp.convert("RGB"), dtype=np.uint8)
    rgba = np.dstack([arr, np.full(arr.shape[:2], 255, dtype=np.uint8)])
    return {"width": comp.width, "height": comp.height,
            "rgbaB64": base64.b64encode(rgba.tobytes()).decode("ascii")}


def suggestion_case(reg: dict, ch: dict) -> dict:
    """建议位一致性：规则 provider 的候选序列、闸门与量化收益。"""
    comp = render_png.composite(render_png.render_layers(reg, ch))
    a = regions.analyze(reg, ch, comp)
    st5 = regions.auto_strokes(a, 5)
    s0 = suggest.suggest(a, [], 5, "rule")
    s5 = suggest.suggest(a, st5, 5, "rule")
    applied, errs = suggest.apply_suggestions(a, st5, s5)
    return {
        "zeroStart": [{"regionId": s["regionId"], "color": s["color"],
                       "confidence": s["confidence"]} for s in s0],
        "fiveStrokes": [{"regionId": s["regionId"], "color": s["color"],
                         "confidence": s["confidence"]} for s in s5],
        "applied": [{"regionId": s["regionId"], "color": s["color"]} for s in applied],
        "applyErrors": errs,
        "off": suggest.suggest(a, st5, 5, "off"),
        "invalid": suggest.validate_suggestions(
            a, [{"regionId": 1, "x": 10, "y": 10, "color": "#000000"}]),
        "evaluate": {k: v for k, v in suggest.evaluate(a, st5, 5).items() if k != "suggestions"},
        "evaluateZero": {k: v for k, v in suggest.evaluate(a, [], 5).items() if k != "suggestions"},
        # v0.12：颜色扩散 provider 的候选序列、区域图与量化评测
        "diffusionZero": _brief(suggest.suggest(a, [], 5, "diffusion")),
        "diffusionFive": _brief(suggest.suggest(a, st5, 5, "diffusion")),
        "diffusionTen": _brief(suggest.suggest(a, regions.auto_strokes(a, 10), 5, "diffusion")),
        "regionGraph": {str(k): v for k, v in suggest._region_graph(a).items()},
        "evaluateDiffusion": {k: v for k, v in suggest.evaluate(a, st5, 5, "diffusion").items()
                              if k != "suggestions"},
        "evaluateDiffusionZero": {k: v for k, v in suggest.evaluate(a, [], 5, "diffusion").items()
                                  if k != "suggestions"},
        # v0.13：Borda 秩聚合融合 provider
        "hybridZero": _brief(suggest.suggest(a, [], 5, "hybrid")),
        "hybridFive": _brief(suggest.suggest(a, st5, 5, "hybrid")),
        "hybridTen": _brief(suggest.suggest(a, regions.auto_strokes(a, 10), 5, "hybrid")),
        "bordaWeights": suggest.BORDA_WEIGHTS,
        "evaluateHybrid": {k: v for k, v in suggest.evaluate(a, st5, 5, "hybrid").items()
                           if k != "suggestions"},
        # v0.14：可调 Borda 权重（三档预设 + 边界权重）
        "bordaPresets": suggest.HYBRID_PRESETS,
        "hybridWeighted": {str(w): _brief(suggest.suggest(a, st5, 5, "hybrid", w))
                           for w in (0.0, 0.2, 0.5, 0.8, 1.0)},
    }


def _brief(suggestions: list[dict]) -> list[dict]:
    return [{"regionId": s["regionId"], "color": s["color"],
             "confidence": s["confidence"], "source": s["source"],
             "reason": s["reason"]} for s in suggestions]


def incremental_case(reg: dict, ch: dict, a: dict) -> dict:
    """增量上色一致性：CSR 索引与全量 colorize 的逐像素等价性。"""
    idx = regions.pixel_index(a["labels"], a["count"])
    strokes = regions.auto_strokes(a, 12)
    img, stats = cz.colorize(a["lineart"], strokes, a["palette"], labels=a["labels"])
    rc = {int(a["labels"][s["y"], s["x"]]): s["color"] for s in strokes}
    inc = regions.paint_incremental(idx, a["w"], a["h"], rc)
    arr = np.asarray(idx["indices"], dtype=np.int32).tobytes()
    return {
        "count": idx["count"], "pixels": idx["pixels"],
        "offsets": idx["offsets"],
        "indicesHash": hashlib.sha256(arr).hexdigest()[:16],
        "pixelIdentical": bool(np.array_equal(np.asarray(img.convert("RGB")), inc)),
        "unfilledRatio": stats["unfilled_ratio"],
        "regionColors": rc,
    }


def pack_case(base: dict) -> dict:
    """部件包一致性：原始包、合并后的部件集合与授权摘要。"""
    raw = [json.loads(p.read_text(encoding="utf-8"))
           for p in sorted((ROOT / "assets" / "packs").glob("*.json"))]
    ext = packs.merge(base, raw)
    return {
        "rawCount": len(raw),
        "validateErrors": {pk["id"]: packs.validate_pack(pk, base) for pk in raw},
        "partCount": sum(len(v) for v in ext["parts"].values()),
        "partsBySlot": {s: [p["id"] for p in ps] for s, ps in ext["parts"].items()},
        "compatibility": [r["id"] for r in ext["compatibility"]],
        "packMeta": [{k: pk[k] for k in ("id", "name", "version", "creator",
                                          "licenseSpdx", "usage", "partCount")}
                     for pk in ext["packs"]],
        "usageSummary": packs.usage_summary(ext),
    }


def pose_case(reg: dict, ch: dict) -> dict:
    """姿态曲线一致性：预设集合、分段插值、blend 结果与闸门。"""
    curve = {"stops": [[0, 0], [0.3, 0.8], [0.7, 0.2], [1, 1]], "interp": "smooth"}
    return {
        "presets": {k: v["values"] for k, v in pose.POSE_PRESETS.items()},
        "interps": list(pose.CURVE_INTERPS),
        "curveSamples": [round(pose.pose_curve_value(curve["stops"], i / 10,
                                                     curve["interp"]), 6) for i in range(11)],
        "blends": {f"{name}@{t}": {k: round(v, 6) for k, v in
                                   pose.blend_presets(ch["expression"], name, t, "smooth").items()}
                   for name in pose.POSE_PRESETS for t in (0, 0.3, 0.7, 1.0)},
        "invalid": {
            "preset": pose.validate_pose(preset="nope"),
            "curve": pose.validate_pose(curve={"stops": [[0.8, 1], [0.1, 0]], "interp": "smooth"}),
            "interp": pose.validate_pose(curve={"stops": [[0, 0], [1, 1]], "interp": "bogus"}),
        },
        "snapshot": pose.pose_snapshot(reg, ch, "happy", 0.6),
    }


def viseme_case() -> dict:
    """音素时间轴 → clip 的确定性契约（含闸门与非法输入）。"""
    tl = viseme.demo_timeline()
    clip = viseme.to_clip(tl)
    bad = [
        {"schema": viseme.SCHEMA, "fps": 24, "duration": 1,
         "events": [{"t": .8, "shape": "A"}, {"t": .2, "shape": "I"}]},
        {"schema": viseme.SCHEMA, "fps": 24, "duration": 1,
         "events": [{"t": .2, "shape": "bogus"}]},
        {"schema": viseme.SCHEMA, "fps": 24, "duration": 1,
         "events": [{"t": .2, "shape": "A", "level": 1.5}]},
    ]
    return {
        "schema": viseme.SCHEMA, "shapes": viseme.VISEME_SHAPES,
        "timeline": tl, "demoValidate": viseme.validate_viseme(tl),
        "clip": clip, "clipValidate": animation.validate_clip(clip, regmod.load_registry()),
        "frameCount": animation.frame_count(clip),
        "invalid": [viseme.validate_viseme(x) for x in bad],
    }


def main():
    reg = regmod.load_registry()
    ch = character.generate(reg, 42)
    comp = render_png.composite(render_png.render_layers(reg, ch))
    a = regions.analyze(reg, ch, comp)
    out = {
        "assetVersion": reg["version"],
        "cases": [fingerprint(reg, character.generate(reg, s)) for s in (0, 1, 42, 777, 2026)],
        "paintCase": paint_case(reg, ch),
        "animationCase": animation_case(),
        "pixelCase": pixel_case(reg, ch),
        "suggestionCase": suggestion_case(reg, ch),
        "incrementalCase": incremental_case(reg, ch, a),
        "packCase": pack_case(reg),
        "poseCase": pose_case(reg, ch),
        "visemeCase": viseme_case(),
    }
    p = ROOT / "eval" / "structure_py.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已生成 {p}（5 个结构用例 + 上色/动画/像素/建议/增量/包/姿态/音素 用例）")


if __name__ == "__main__":
    main()
