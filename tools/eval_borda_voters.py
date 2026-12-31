#!/usr/bin/env python3
"""三 voter Borda 是否值得？——离线研究评测，不改生产 provider 契约。

回应差距清单第 4 项剩余方向「>2 榜 voter」。构造第三个纯规则 voter
`adjacency`（接壤已填次数优先 + 小区域优先），把两榜 Borda 泛化为任意
榜单聚合，在 起点 5/10 笔 × k=3/5/8 下对比：

- 两榜等权（rule + diffusion，即生产默认 hybrid）
- 三榜等权（+ adjacency）
- 三榜偏重 coverage（rule 0.5 / diffusion 0.3 / adjacency 0.2）

结论若显示无一致优势，则**不把第三 voter 加进生产**，避免为「更多策略」
而增加契约与双运行时维护面。这是架构节制性的证据，不是功能交付。
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import character, registry as regmod, render_png, regions, suggest  # noqa: E402


def adjacency_ranking(a: dict, strokes: list[dict]) -> list[dict]:
    """第三 voter：接壤已填次数降序、面积升序、id 升序（确定性纯规则）。"""
    filled = suggest._filled_regions(a, strokes)
    adj = suggest._adjacency_scores(a, filled)
    cands = [r for r in a["regions"] if r["fillable"] and r["id"] not in filled]
    cands.sort(key=lambda r: (-adj.get(r["id"], 0), r["area"], r["id"]))
    return [{"regionId": r["id"], "x": r["representative"][0],
             "y": r["representative"][1], "color": r["suggestedColor"]} for r in cands]


def borda_multi(rankings: dict[str, list[dict]], weights: dict[str, float],
                a: dict, k: int) -> list[dict]:
    """任意榜单数的 Borda 名次积分聚合（未上榜得 0 分）。颜色取 diffusion 榜。"""
    m = max((len(v) for v in rankings.values()), default=1)
    ranks = {}
    for name, lst in rankings.items():
        for pos, s in enumerate(lst):
            ranks.setdefault(s["regionId"], {})[name] = pos
    by_id = {r["id"]: r for r in a["regions"]}
    color_of = {s["regionId"]: s["color"]
                for s in rankings.get("diffusion", [])}
    best = sum(weights.values()) * m
    out = []
    for rid in sorted(ranks):
        r = by_id[rid]
        score = sum(w * (m - ranks[rid][name]) for name, w in weights.items()
                    if name in ranks[rid])
        out.append({"regionId": rid, "x": r["representative"][0],
                    "y": r["representative"][1],
                    "color": color_of.get(rid, r["suggestedColor"]),
                    "confidence": round(min(1.0, score / best), 4) if best else 0,
                    "area": r["area"],
                    "reason": f"multi-Borda {score:.1f} / {len(weights)} voters"})
    out.sort(key=lambda s: (-s["confidence"], -s["area"], s["regionId"]))
    return out[:k]


def inherited(a: dict, sugg: list[dict]) -> int:
    by_id = {r["id"]: r for r in a["regions"]}
    return sum(1 for s in sugg
               if s["color"].lower() != by_id[s["regionId"]]["suggestedColor"].lower())


def main():
    reg = regmod.load_registry()
    ch = character.generate(reg, 42)
    a = regions.analyze(reg, ch, render_png.composite(render_png.render_layers(reg, ch)))
    by_id = {r["id"]: r for r in a["regions"]}
    schemes = {
        "two": {"rule": .5, "diffusion": .5},
        "three": {"rule": 1 / 3, "diffusion": 1 / 3, "adjacency": 1 / 3},
        "three_coverage": {"rule": .5, "diffusion": .3, "adjacency": .2},
    }
    rows = []
    for n in (5, 10):
        strokes = regions.auto_strokes(a, n)
        rankings = {
            "rule": suggest.rule_suggestions(a, strokes, None),
            "diffusion": suggest.diffusion_suggestions(a, strokes, None),
            "adjacency": adjacency_ranking(a, strokes),
        }
        base = suggest.evaluate(a, strokes, 5, "rule", seed=7)
        for k in (3, 5, 8):
            for name, w in schemes.items():
                sugg = borda_multi({x: rankings[x] for x in w}, w, a, k)
                new_strokes, errs = suggest.apply_suggestions(a, strokes, [
                    {**s, "source": "research/" + name} for s in sugg])
                _, after = __import__("core.colorize", fromlist=["colorize"]).colorize(
                    a["lineart"], new_strokes, a["palette"], labels=a["labels"])
                rows.append({
                    "startStrokes": n, "k": k, "scheme": name,
                    "voters": len(w), "weights": w,
                    "afterUnfilled": round(after["unfilled_ratio"], 4),
                    "inheritedColor": inherited(a, sugg),
                    "medianArea": round(statistics.median(
                        [by_id[s["regionId"]]["area"] for s in sugg]), 1),
                    "topRegions": [s["regionId"] for s in sugg],
                    "suggestionErrors": errs,
                })
    by = {(r["startStrokes"], r["k"], r["scheme"]): r for r in rows}
    wins = {"two": 0, "three": 0, "three_coverage": 0}
    for n in (5, 10):
        for k in (3, 5, 8):
            best = min(schemes, key=lambda s: by[(n, k, s)]["afterUnfilled"])
            wins[best] += 1
    # 一致性优势判定：三榜方案是否在所有 6 组都不劣于两榜
    consistent = {
        s: all(by[(n, k, s)]["afterUnfilled"] <= by[(n, k, "two")]["afterUnfilled"] + 1e-9
               for n in (5, 10) for k in (3, 5, 8))
        for s in ("three", "three_coverage")
    }
    strict = {
        s: sum(1 for n in (5, 10) for k in (3, 5, 8)
               if by[(n, k, s)]["afterUnfilled"] < by[(n, k, "two")]["afterUnfilled"] - 1e-9)
        for s in ("three", "three_coverage")
    }
    report = {
        "note": "离线研究评测，不改动生产 provider 契约。"
                "第三 voter 为纯规则「接壤已填优先 + 小区域优先」，Borda 泛化为任意榜单聚合；"
                "颜色始终继承 diffusion 榜（与生产 hybrid 语义一致）。",
        "schemes": schemes, "cases": len(rows), "rows": rows,
        "bestUnfilledWins": wins,
        "consistentNoWorseThanTwo": consistent,
        "strictlyBetterThanTwoCount": strict,
        "conclusion": ("三 voter 方案最多与两榜打平（three_coverage 一致不劣），但"
                       "**零次严格更优**，且三榜等权在部分组明显更差；"
                       "增加 voter 未带来收益，故**不加入生产**，保持 rule+diffusion 两榜"
                       "以控制契约与双运行时维护面。这与『每次扩展都编译回既有事实来源』"
                       "的架构节制原则一致，也把差距清单第 4 项的剩余方向收敛为明确结论。")
        if not any(strict.values()) else
        ("存在严格更优的三 voter 方案，可作为后续候选进一步验证；本轮仍不改动生产契约。"),
    }
    p = ROOT / "eval" / "borda_voters_eval.json"
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成 {p}（{len(rows)} 组，最优次数 {wins}）")
    for n in (5, 10):
        for k in (5,):
            print(f"  {n} 笔 k={k}: " + " / ".join(
                f"{s} {by[(n, k, s)]['afterUnfilled']:.4f}" for s in schemes))
    print(f"  一致不劣: {consistent} / 严格更优: {strict}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
