#!/usr/bin/env python3
"""生成「张嘴口型工作室」演示部件包：带 morph.param=mouthOpen 的嘴部件。

v0.9 把 mouthOpen 加入参数集；参数只是驱动信号，必须有资产图元承接。
本包提供最低限度的演示：椭圆嘴按 mouthOpen 纵向缩放（sy 0.12→1.0），
配合上唇线，使音素轨的 A/O/U 等口型能看到实际张嘴变化。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import packs, registry as regmod, shapes  # noqa: E402


def mouth_part(pid: str, label: str, width: int, sy_end: float) -> dict:
    cx, cy = 256, 338
    return {
        "id": pid, "label": label,
        "licenseSpdx": "CC0-1.0", "license": "CC0-1.0",
        "colorSlots": [],
        "layers": [{"name": "mouth", "shapes": [
            {
                "type": "ellipse",
                "bbox": [cx - width / 2, cy - 17, cx + width / 2, cy + 17],
                "fill": "$accent", "stroke": "$line", "stroke_width": 2.5,
                "morph": {"param": "mouthOpen", "kind": "scale",
                          "sx": [1, 1], "sy": [0.12, sy_end],
                          "anchor": [cx, cy]},
            },
            {
                "type": "polyline",
                "points": [[cx - width / 2 - 4, cy - 16], [cx, cy - 20],
                           [cx + width / 2 + 4, cy - 16]],
                "stroke": "$line", "stroke_width": 2,
                "morph": {"param": "mouthOpen", "kind": "translate",
                          "dy": -6},
            },
        ]}],
    }


def build() -> dict:
    return {
        "schema": packs.PACK_SCHEMA, "id": "pack_mouth_studio", "name": "张嘴口型工作室",
        "version": "1.0.0", "creator": "AAS 程序化生成器", "licenseSpdx": "CC0-1.0",
        "usage": packs.usage(True, True, True, True),
        "description": "morph.param=mouthOpen 演示：音素轨驱动的椭圆张嘴部件",
        "colorOptions": {},
        "parts": {"mouth": [
            mouth_part("mo_open_small", "张嘴·小", 44, 0.85),
            mouth_part("mo_open_wide", "张嘴·大", 60, 1.0),
        ]},
        "compatibility": [],
    }


def main():
    pk = build()
    outdir = ROOT / "examples" / "packs"
    outdir.mkdir(parents=True, exist_ok=True)
    p = outdir / "pack_mouth_studio.json"
    p.write_text(json.dumps(pk, ensure_ascii=False, indent=2), encoding="utf-8")
    reg = regmod.load_registry()
    errs = packs.validate_pack(pk, reg)
    print(f"已生成 {p}（{len(pk['parts']['mouth'])} 个张嘴部件）")
    print("闸门校验:", errs or "PASS")
    ext = packs.merge(reg, [pk])
    # 跨运行时指纹：每个部件在 mouthOpen 0/0.5/1 下的 bbox 与图元几何
    cases = {}
    for part in pk["parts"]["mouth"]:
        cases[part["id"]] = {}
        for v in (0.0, 0.5, 1.0):
            sh = part["layers"][0]["shapes"]
            cases[part["id"]][str(v)] = [
                {k: val for k, val in (
                    ("bbox", shapes.apply_morph(s, {"mouthOpen": v}).get("bbox")),
                    ("points", shapes.apply_morph(s, {"mouthOpen": v}).get("points")))
                 if val is not None}
                for s in sh]
    fp = ROOT / "eval" / "mouth_pack_samples.json"
    fp.write_text(json.dumps({"packHash": packs.pack_hash(pk), "cases": cases,
                              "partCount": sum(len(v) for v in ext["parts"].values())},
                             ensure_ascii=False, indent=2), encoding="utf-8")
    print("已生成", fp)
    for k, v in cases.items():
        print(" ", k, "闭合 bbox", v["0.0"][0]["bbox"], "张开 bbox", v["1.0"][0]["bbox"])


if __name__ == "__main__":
    main()
