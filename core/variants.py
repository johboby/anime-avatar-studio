"""变体探索：确定性派生候选 seed、生成候选集、多样性/合规评测与联系表元数据。

与 web/engine.js 的 variantSeeds 同构（32 位 LCG + 序号扰动，Math.imul 语义），
因此候选序列可跨运行时逐项比对；角色内容仍沿用各运行时既有的确定性生成，
只比对结构量而非快照值（与项目一贯口径一致）。

零模型、零网络：变体只是「在合法资产空间里换一个 seed 再采样一次」。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import character, registry as regmod

MASK = 0xFFFFFFFF
MUL = 1664525
INC = 1013904223
GOLDEN = 0x9E3779B9
DEFAULT_COUNT = 8
COUNTS = (4, 8, 12)


def variant_seeds(base: int, n: int) -> list[int]:
    """跨运行时同构的确定性候选 seed 序列（与 engine.js variantSeeds 一致）。"""
    x = base & MASK
    out = []
    for i in range(n):
        x = (MUL * x + INC + (i + 1) * GOLDEN) & MASK
        out.append(x)
    return out


def variants(reg: dict, base: int, n: int = DEFAULT_COUNT) -> list[dict]:
    seeds = variant_seeds(base, n)
    return [character.generate(reg, s) for s in seeds]


def combo_key(ch: dict) -> str:
    blob = json.dumps(ch["parts"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def palette_key(ch: dict) -> str:
    return "|".join(f"{k}={v}" for k, v in sorted(ch["colors"].items()))


def evaluate(reg: dict, base: int, n: int = DEFAULT_COUNT) -> dict:
    """变体板的量化评测：多样性、合法性、合规与结构量。"""
    from . import packs
    cs = variants(reg, base, n)
    seeds = [c["seed"] for c in cs]
    combos = [combo_key(c) for c in cs]
    palettes = [palette_key(c) for c in cs]
    errors = [character.validate(reg, c) for c in cs]
    layer_counts, shape_counts = [], []
    for c in cs:
        flat = regmod.flat_layers(reg, c["parts"], c["expression"])
        layer_counts.append(len(flat))
        shape_counts.append(sum(len(m["shapes"]) for m in flat))
    usage = packs.usage_summary(reg)
    return {
        "note": "变体板量化评测：候选 seed 由跨运行时同构 LCG 派生；角色内容仍由各运行时既有确定性生成器采样，"
                "本表只比较结构量与 seed 序列，不比较参数快照值（JS 用 FNV-1a、Python 用 SHA256）。",
        "base": base, "n": n, "seeds": seeds,
        "uniqueSeeds": len(set(seeds)),
        "uniqueCombos": len(set(combos)),
        "uniquePalettes": len(set(palettes)),
        "comboDiversity": round(len(set(combos)) / n, 4) if n else 0,
        "paletteDiversity": round(len(set(palettes)) / n, 4) if n else 0,
        "validationErrors": sum(len(e) for e in errors),
        "layerCounts": layer_counts, "shapeCounts": shape_counts,
        "nonCommercialBlockers": usage["blockers"],
        "combos": combos,
        "characters": [{"seed": c["seed"], "id": c["id"], "parts": c["parts"],
                        "colors": c["colors"], "comboKey": k,
                        "parameterSnapshot": c["parameterSnapshot"]}
                       for c, k in zip(cs, combos)],
    }


def contact_sheet_meta(base: int, n: int, cell: int = 128, cols: int = 4) -> dict:
    """联系表布局元数据：格数、尺寸、每格坐标与 seed 槽位（跨运行时同构）。"""
    rows = (n + cols - 1) // cols
    cells = [{"index": i, "col": i % cols, "row": i // cols,
              "x": (i % cols) * cell, "y": (i // cols) * cell,
              "w": cell, "h": cell, "seed": variant_seeds(base, n)[i]}
             for i in range(n)]
    return {"base": base, "n": n, "cell": cell, "cols": cols, "rows": rows,
            "width": cols * cell, "height": rows * cell, "cells": cells}


def save_eval(reg: dict, base: int, n: int, outdir: str | Path) -> dict:
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    ev = evaluate(reg, base, n)
    (out / "variants_eval.json").write_text(
        json.dumps(ev, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "variants_sheet.json").write_text(
        json.dumps(contact_sheet_meta(base, n), ensure_ascii=False, indent=2), encoding="utf-8")
    return ev
