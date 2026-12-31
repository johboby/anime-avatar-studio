#!/usr/bin/env python3
"""生成「曲线表情工作室」演示部件包：把分段参数曲线写进图元 morph。

对应扩展点「把参数曲线下沉到图元层」：每个部件自带 `morph.curve` 的
stops/interp，使同一条滑杆在不同图元上产生不同的非线性响应，
而不需要任何神经网络或额外运行时逻辑。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import packs, shapes  # noqa: E402

LINE = "$line"
CURVES = {
    "lazy": {"stops": [[0, 0], [0.35, 0], [0.75, 0.6], [1, 1]], "interp": "smooth"},
    "snap": {"stops": [[0, 0], [0.25, 0.9], [0.5, 1], [1, 1]], "interp": "easeOut"},
    "pulse": {"stops": [[0, 0], [0.5, 1], [1, 0]], "interp": "sine"},
    "linear": {"stops": [[0, 0], [1, 1]], "interp": "linear"},
}


def curve_shape(cname: str, param: str = "blink") -> dict:
    """带曲线驱动的眨眼图元：不同曲线产生不同的闭合节奏。"""
    return {
        "type": "ellipse", "bbox": [190, 250, 242, 298],
        "fill": "$white", "stroke": LINE, "stroke_width": 3,
        "morph": {"param": param, "kind": "scale", "sx": [1, 1], "sy": [1, 0.1],
                  "anchor": [216, 274], "curve": CURVES[cname]},
    }


def build() -> dict:
    parts = {"eyes": []}
    for cname in CURVES:
        sh = [curve_shape(cname),
              {"type": "ellipse", "bbox": [270, 250, 322, 298], "fill": "$white",
               "stroke": LINE, "stroke_width": 3,
               "morph": {"param": "blink", "kind": "scale", "sx": [1, 1], "sy": [1, 0.1],
                         "anchor": [296, 274], "curve": CURVES[cname]}}]
        for cx in (216, 296):
            sh.append({"type": "ellipse", "bbox": [cx - 12, 258, cx + 12, 290],
                       "fill": "$iris", "stroke": "none", "stroke_width": 1,
                       "morph": {"param": "blink", "kind": "scale", "sx": [1, 1],
                                 "sy": [1, 0.1], "anchor": [cx, 274], "curve": CURVES[cname]},
                       "chained": ["gaze"]})
        parts["eyes"].append({
            "id": f"ey_curve_{cname}", "label": f"曲线眼·{cname}",
            "licenseSpdx": "CC0-1.0", "license": "CC0-1.0",
            "colorSlots": ["white", "iris"],
            "layers": [{"name": "eye", "shapes": sh}],
        })
    return {
        "schema": packs.PACK_SCHEMA, "id": "pack_curve_studio", "name": "曲线表情工作室",
        "version": "1.0.0", "creator": "AAS 程序化生成器", "licenseSpdx": "CC0-1.0",
        "usage": packs.usage(True, True, True, True),
        "description": "morph.curve 演示：同一 blink 滑杆在 4 种分段曲线下产生不同闭合节奏",
        "colorOptions": {}, "parts": parts, "compatibility": [],
    }


def main():
    pk = build()
    outdir = ROOT / "examples" / "packs"
    outdir.mkdir(parents=True, exist_ok=True)
    p = outdir / "pack_curve_studio.json"
    p.write_text(json.dumps(pk, ensure_ascii=False, indent=2), encoding="utf-8")
    from core import registry as regmod
    reg = regmod.load_registry()
    errs = packs.validate_pack(pk, reg)
    print(f"已生成 {p}（{len(pk['parts']['eyes'])} 个曲线部件）")
    print("闸门校验:", errs or "PASS")
    ext = packs.merge(reg, [pk])
    # 每个 curve 在各滑杆强度下的 morph_t，用于跨运行时比对
    samples = {}
    for part in pk["parts"]["eyes"]:
        sh = part["layers"][0]["shapes"][0]
        samples[part["id"]] = [round(shapes.morph_t(sh, {"blink": i / 10}), 6)
                               for i in range(11)]
    fp = ROOT / "eval" / "curve_pack_samples.json"
    fp.write_text(json.dumps({"packHash": packs.pack_hash(pk), "samples": samples,
                              "partCount": sum(len(v) for v in ext["parts"].values()),
                              "curves": CURVES}, ensure_ascii=False, indent=2),
                  encoding="utf-8")
    print("已生成", fp)
    for k, v in samples.items():
        print(" ", k, v[:5], "...")


if __name__ == "__main__":
    main()
