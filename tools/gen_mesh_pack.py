#!/usr/bin/env python3
"""生成「网格变形工作室」演示部件包：带顶点权重的三角网格部件。

对应报告路线三的最小内核：参数 → 顶点偏移的加权求和（线性 blendshape / deformer 权重），
编译成标准 polygon 后完全复用既有渲染与导出链路，不需要任何模型或专有格式。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import mesh as meshmod, packs, registry as regmod  # noqa: E402


def build_mouth_mesh(name: str = "soft", gain: float = 1.0) -> dict:
    """4×3 顶点网格（嘴周区域），三角形按棋盘填充。

    权重：smile 让嘴角上扬并向两侧展开；headTilt 让整体轻微倾斜；
    browRaise 让上排顶点上移。不同顶点权重不同 —— 这正是 deformer 的核心。
    """
    xs = [216, 240, 272, 296]
    ys = [318, 336, 354]
    verts = [[x, y] for y in ys for x in xs]
    weights = []
    for r, y in enumerate(ys):
        for c, x in enumerate(xs):
            edge = (c - 1.5) / 1.5          # 左右 [-1,1]
            row = (r - 1) / 1.0              # 上中下 [-1,0,1]
            weights.append([
                {"param": "smile", "dx": edge * 9 * gain, "dy": -abs(edge) * 10 * gain - row * 2},
                {"param": "headTilt", "dx": (y - 336) * 0.06, "dy": 0},
                {"param": "browRaise", "dx": 0, "dy": -4 * gain if r == 0 else 0},
            ])
    tris = []
    for r in range(len(ys) - 1):
        for c in range(len(xs) - 1):
            a = r * len(xs) + c
            b, d, e = a + 1, a + len(xs), a + len(xs) + 1
            fill = "$skinShade" if (r + c) % 2 == 0 else "$skin"
            tris.append([a, b, d, fill])
            tris.append([b, e, d, fill])
    return {"vertices": verts, "weights": weights, "triangles": tris, "opacity": 1.0}


def build() -> dict:
    parts = {"mouth": []}
    for name, gain in (("soft", 0.6), ("wide", 1.4)):
        m = build_mouth_mesh(name, gain)
        parts["mouth"].append({
            "id": f"mo_mesh_{name}", "label": f"网格嘴·{name}",
            "licenseSpdx": "CC0-1.0", "license": "CC0-1.0",
            "colorSlots": ["skin", "skinShade"],
            "layers": [{"name": "mesh", "mesh": m}],
        })
    return {
        "schema": packs.PACK_SCHEMA, "id": "pack_mesh_studio", "name": "网格变形工作室",
        "version": "1.0.0", "creator": "AAS 程序化生成器", "licenseSpdx": "CC0-1.0",
        "usage": packs.usage(True, True, True, True),
        "description": "三角网格 + 顶点权重驱动的 deformer 演示（线性 blendshape 最小内核）",
        "colorOptions": {}, "parts": parts, "compatibility": [],
    }


def main():
    pk = build()
    outdir = ROOT / "examples" / "packs"
    outdir.mkdir(parents=True, exist_ok=True)
    p = outdir / "pack_mesh_studio.json"
    p.write_text(json.dumps(pk, ensure_ascii=False, indent=2), encoding="utf-8")
    reg = regmod.load_registry()
    errs = packs.validate_pack(pk, reg)
    print(f"已生成 {p}（{len(pk['parts']['mouth'])} 个网格部件）")
    print("闸门校验:", errs or "PASS")
    ext = packs.merge(reg, [pk])
    # 跨运行时指纹：每个网格在若干 expression 下的顶点/包围盒/编译图元数
    exprs = {
        "neutral": {"blink": 0, "gazeX": 0, "gazeY": 0, "smile": .5,
                    "browRaise": 0, "headTilt": 0},
        "happy": {"blink": .2, "gazeX": 0, "gazeY": 0, "smile": 1,
                  "browRaise": .6, "headTilt": .3},
        "tilt": {"blink": 0, "gazeX": .5, "gazeY": -.5, "smile": 0,
                 "browRaise": 0, "headTilt": -1},
    }
    cases = {}
    for part in pk["parts"]["mouth"]:
        m = part["layers"][0]["mesh"]
        cases[part["id"]] = {k: meshmod.mesh_summary(m, v) for k, v in exprs.items()}
        cases[part["id"]]["compiledNeutral"] = [
            {"points": s["points"], "fill": s["fill"]}
            for s in meshmod.compile_mesh(m, exprs["neutral"])]
    fp = ROOT / "eval" / "mesh_pack_samples.json"
    fp.write_text(json.dumps({"packHash": packs.pack_hash(pk), "cases": cases,
                              "expressions": exprs,
                              "partCount": sum(len(v) for v in ext["parts"].values())},
                             ensure_ascii=False, indent=2), encoding="utf-8")
    print("已生成", fp)
    for k, v in cases.items():
        n = v["neutral"]
        print(f"  {k}: {n['vertexCount']} 顶点 / {n['triangleCount']} 三角 / "
              f"编译 {n['compiledShapes']} 图元 / bbox {n['bbox']}")


if __name__ == "__main__":
    main()
