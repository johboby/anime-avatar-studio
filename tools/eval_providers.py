#!/usr/bin/env python3
"""建议位 provider 对比研究：rule（面积优先） vs diffusion（区域邻接图颜色扩散）。

评测刻意不只看「未填率」一个指标：扩散类方法源自交互式上色文献里
「减少用户逐个小区域点击」的目标，与「最快降低像素未填率」并不等价。
因此同时给出建议区域的中位面积、小区域覆盖数、继承邻色比例与接壤已填比例。
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import character, registry as regmod, render_png, regions, suggest  # noqa: E402


def describe(a: dict, strokes: list[dict], suggestions: list[dict]) -> dict:
    by_id = {r["id"]: r for r in a["regions"]}
    areas = [by_id[s["regionId"]]["area"] for s in suggestions]
    median_area = statistics.median(areas) if areas else 0
    small = sum(1 for x in areas if x < median_area) if areas else 0
    inherited = sum(1 for s in suggestions
                    if s["color"].lower() != by_id[s["regionId"]]["suggestedColor"].lower())
    filled = suggest._filled_regions(a, strokes)
    adj = suggest._adjacency_scores(a, filled)
    touching = sum(1 for s in suggestions if adj.get(s["regionId"], 0) > 0)
    return {
        "suggestions": len(suggestions),
        "medianArea": round(median_area, 1),
        "smallRegions": small,
        "inheritedColor": inherited,
        "touchingFilled": touching,
        "meanConfidence": round(statistics.mean(s["confidence"] for s in suggestions), 4)
        if suggestions else 0,
    }


def borda_consistency(a: dict) -> dict:
    """验证融合榜的 Borda 名次积分确实来自两榜，且颜色继承 diffusion 榜。"""
    st = regions.auto_strokes(a, 5)
    rule = suggest.rule_suggestions(a, st, None)
    diff = suggest.diffusion_suggestions(a, st, None)
    hyb = suggest.hybrid_suggestions(a, st, None)
    rr = {s["regionId"]: i for i, s in enumerate(rule)}
    dr = {s["regionId"]: i for i, s in enumerate(diff)}
    dc = {s["regionId"]: s["color"] for s in diff}
    m = max(len(rule), len(diff), 1)
    ok = True
    for i, s in enumerate(hyb):
        rid = s["regionId"]
        want = (.5 * (m - rr.get(rid, m)) + .5 * (m - dr.get(rid, m)))
        if abs(s["confidence"] - min(1, want / (2 * m * .5))) > 1e-4:
            ok = False
        if s["color"] != dc.get(rid):
            ok = False
    return {"candidates": len(hyb), "weights": suggest.BORDA_WEIGHTS,
            "scoreAndColorConsistent": ok,
            "inheritedColorTop5": sum(1 for s in hyb[:5]
                                      if s["color"] != next(r["suggestedColor"]
                                                            for r in a["regions"] if r["id"] == s["regionId"]))}


def main():
    reg = regmod.load_registry()
    ch = character.generate(reg, 42)
    a = regions.analyze(reg, ch, render_png.composite(render_png.render_layers(reg, ch)))
    by_id = {r["id"]: r for r in a["regions"]}
    fillable = [r for r in a["regions"] if r["fillable"]]
    median_fillable = statistics.median(r["area"] for r in fillable)
    rows = []
    for n in (0, 5, 10):
        strokes = regions.auto_strokes(a, n)
        for k in (3, 5, 8):
            for p in ("rule", "diffusion", "hybrid"):
                e = suggest.evaluate(a, strokes, k, p, seed=7)
                d = describe(a, strokes, e["suggestions"])
                rows.append({
                    "startStrokes": n, "k": k, "provider": p,
                    "beforeUnfilled": round(e["beforeUnfilled"], 4),
                    "afterUnfilled": round(e["afterUnfilled"], 4),
                    "randomBaselineUnfilled": round(e["randomBaselineUnfilled"], 4),
                    "improvement": e["improvement"],
                    "gainOverRandom": e["gainOverRandom"],
                    "suggestionErrors": e["suggestionErrors"],
                    **d,
                    "smallByGlobalMedian": sum(
                        1 for s in e["suggestions"]
                        if by_id[s["regionId"]]["area"] < median_fillable / 4),
                })
    graph = suggest._region_graph(a)
    report = {
        "note": "起点 0/5/10 笔 × k=3/5/8 × 3 provider；未填率按像素计。"
                "diffusion 面向『从已有笔触向邻近小区域扩散』，rule 面向『最快降低未填率』，"
                "hybrid 用 Borda 秩聚合等权融合两榜并继承邻色；"
                "三者目标函数不同，故同时给出小区域覆盖与继承邻色指标，不得只按未填率断言优劣。",
        "regions": a["count"], "fillableRegions": len(fillable),
        "medianFillableArea": round(median_fillable, 1),
        "graphNodes": len(graph),
        "graphEdges": sum(len(v) for v in graph.values()) // 2,
        "providers": list(suggest.PROVIDERS),
        "borda": borda_consistency(a),
        "rows": rows,
    }
    p = ROOT / "eval" / "provider_eval.json"
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成 {p}（{len(rows)} 组评测，{report['graphNodes']} 节点 / {report['graphEdges']} 边）")
    for n in (0, 5, 10):
        for k in (5,):
            for r in rows:
                if r["startStrokes"] == n and r["k"] == k:
                    print(f"  {n}笔 k={k} {r['provider']:9s} 未填 {r['afterUnfilled']:.4f} "
                          f"(随机 {r['randomBaselineUnfilled']:.4f}) "
                          f"中位面积 {r['medianArea']:.0f} 小区域 {r['smallByGlobalMedian']} "
                          f"继承邻色 {r['inheritedColor']}")


if __name__ == "__main__":
    main()
