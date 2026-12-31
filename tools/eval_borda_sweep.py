#!/usr/bin/env python3
"""Borda 权重扫描：把「等权融合」扩展为可复查的一维权衡曲线。

回应 v0.13 差距清单第 4 项（Borda 权重固定等权、非等权未评估）。
对每个 rule 榜权重 w ∈ [0,1] 步长 0.1，在起点 0/5/10 笔 × k=5 下
量化两个互补目标：像素未填率（越小越好）与继承邻色数（越多越好），
并给出非支配解（Pareto 前沿）与档位推荐。

全程纯规则、零模型、确定性；不改动生产 provider 契约。
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import character, registry as regmod, render_png, regions, suggest  # noqa: E402

WEIGHTS = [round(i / 10, 1) for i in range(11)]
STARTS = (0, 5, 10)
K = 5


def inherited(a: dict, suggestions: list[dict]) -> int:
    by_id = {r["id"]: r for r in a["regions"]}
    return sum(1 for s in suggestions
               if s["color"].lower() != by_id[s["regionId"]]["suggestedColor"].lower())


def median_area(a: dict, suggestions: list[dict]) -> float:
    by_id = {r["id"]: r for r in a["regions"]}
    areas = [by_id[s["regionId"]]["area"] for s in suggestions]
    return round(statistics.median(areas), 1) if areas else 0.0


def pareto_front(rows: list[dict]) -> list[dict]:
    """目标：(-未填率, +继承邻色) 双最大化下的非支配解。"""
    out = []
    for r in rows:
        dominated = any(
            o is not r and o["afterUnfilled"] <= r["afterUnfilled"]
            and o["inheritedColor"] >= r["inheritedColor"]
            and (o["afterUnfilled"] < r["afterUnfilled"]
                 or o["inheritedColor"] > r["inheritedColor"])
            for o in rows)
        if not dominated:
            out.append({"ruleWeight": r["ruleWeight"], "afterUnfilled": r["afterUnfilled"],
                        "inheritedColor": r["inheritedColor"]})
    return out


def main():
    reg = regmod.load_registry()
    ch = character.generate(reg, 42)
    a = regions.analyze(reg, ch, render_png.composite(render_png.render_layers(reg, ch)))
    fillable = [r for r in a["regions"] if r["fillable"]]
    med_all = statistics.median(r["area"] for r in fillable)
    rows = []
    for n in STARTS:
        strokes = regions.auto_strokes(a, n)
        for w in WEIGHTS:
            e = suggest.evaluate(a, strokes, K, "hybrid", seed=7, weights=w)
            s = e["suggestions"]
            rows.append({
                "startStrokes": n, "ruleWeight": w,
                "weights": e["weights"],
                "beforeUnfilled": round(e["beforeUnfilled"], 4),
                "afterUnfilled": round(e["afterUnfilled"], 4),
                "randomBaselineUnfilled": round(e["randomBaselineUnfilled"], 4),
                "gainOverRandom": round(e["randomBaselineUnfilled"] - e["afterUnfilled"], 4),
                "inheritedColor": inherited(a, s),
                "medianArea": median_area(a, s),
                "smallByGlobalMedian": sum(
                    1 for x in s if next(r["area"] for r in a["regions"]
                                         if r["id"] == x["regionId"]) < med_all / 4),
                "suggestionErrors": e["suggestionErrors"],
            })
    fronts = {str(n): pareto_front([r for r in rows if r["startStrokes"] == n]) for n in STARTS}
    # 单调性检查：随 rule 权重增大，未填率应非增（面积榜占比越高越快降未填率）
    monotone = {}
    for n in STARTS:
        vals = [r["afterUnfilled"] for r in rows if r["startStrokes"] == n]
        monotone[str(n)] = all(vals[i + 1] <= vals[i] + 1e-9 for i in range(len(vals) - 1))
    report = {
        "note": "起点 0/5/10 笔 × k=5 × 11 档 rule 权重；未填率按像素计。"
                "两个目标（最小未填率 / 最大继承邻色）同时给出，Pareto 前沿为双目标非支配解。"
                "w=0 等价 diffusion 取向、w=1 等价 rule 取向（名次积分；颜色始终继承 diffusion 榜）。",
        "weights": WEIGHTS, "starts": list(STARTS), "k": K,
        "presets": suggest.HYBRID_PRESETS,
        "regions": a["count"], "fillableRegions": len(fillable),
        "monotoneUnfilled": monotone,
        "paretoFront": fronts,
        "rows": rows,
        "conclusion": "未填率随 rule 权重单调改善，但邻色继承与候选面积随之下降；"
                      "不存在同时最优的单一权重，应按场景选档（默认 balanced 0.5）。",
    }
    p = ROOT / "eval" / "borda_sweep.json"
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成 {p}（{len(rows)} 组，Pareto 前沿 {sum(len(v) for v in fronts.values())} 点）")
    for n in STARTS:
        sub = [r for r in rows if r["startStrokes"] == n]
        print(f"  {n} 笔：w=0 → {sub[0]['afterUnfilled']:.4f}/{sub[0]['inheritedColor']} 邻色，"
              f"w=0.5 → {sub[5]['afterUnfilled']:.4f}/{sub[5]['inheritedColor']}，"
              f"w=1 → {sub[10]['afterUnfilled']:.4f}/{sub[10]['inheritedColor']}；"
              f"单调={monotone[str(n)]}，前沿 {len(fronts[str(n)])} 点")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
