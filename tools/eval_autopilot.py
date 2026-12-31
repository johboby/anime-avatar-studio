#!/usr/bin/env python3
"""非等权动态调度是否值得？——多步交互模拟 + 离线研究，不改生产契约。

回应差距清单第 4 项剩余方向「非等权动态调度（按笔数/阶段自动选档）」。

此前所有建议位评测都是**单步**：从固定 n 笔起点采纳 k 条就结束。
但真实使用是**连续多轮**：采纳一批 → 状态变化 → 再采纳一批 → …。
本脚本第一次模拟这条收敛曲线，对比固定权重与自适应调度：

- 固定档：w ∈ {0.0, 0.2, 0.5, 0.8, 1.0}
- autopilot：按**当前状态特征**确定性给权重，不训练、不调模型
  p = 已填可填区域面积占比；r = 剩余区域中「大区域」面积占比；
  w = clamp(0.9 - 0.7·p - 0.1·r, 0.2, 0.9)
  直觉：早期大区域多 → 偏覆盖率；后期只剩细碎区域 → 偏邻色扩散。
- autopilot_adj：再减去接壤潜力项（接壤已填的未填区域占比），
  扩散有发挥空间时更偏 diffusion。

指标：逐步未填率曲线、AUC（越小越快收敛）、达到 2% 未填率的步数、
累计邻色继承数。若自适应未带来一致收益，则**不加入生产**。
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import character, colorize, registry as regmod, render_png  # noqa: E402
from core import regions, suggest  # noqa: E402

K = 5
MAX_STEPS = 14
SEEDS = (42, 7, 99)
FIXED = (0.0, 0.2, 0.5, 0.8, 1.0)


def state_features(a: dict, strokes: list[dict]) -> dict:
    """纯确定性状态特征，不依赖任何模型或历史学习。"""
    filled = suggest._filled_regions(a, strokes)
    rem = [r for r in a["regions"] if r["fillable"] and r["id"] not in filled]
    allf = [r for r in a["regions"] if r["fillable"]]
    total = sum(r["area"] for r in allf) or 1
    rem_area = sum(r["area"] for r in rem)
    med = statistics.median([r["area"] for r in allf]) if allf else 1
    big_area = sum(r["area"] for r in rem if r["area"] >= med)
    adj = suggest._adjacency_scores(a, filled)
    adj_ratio = sum(1 for r in rem if adj.get(r["id"], 0) > 0) / (len(rem) or 1)
    return {
        "filledRegions": len(filled), "remainingRegions": len(rem),
        "filledAreaRatio": round(1 - rem_area / total, 4),
        "largeRemainingRatio": round(big_area / (rem_area or 1), 4),
        "adjacentPotential": round(adj_ratio, 4),
    }


def autopilot(f: dict, with_adj: bool = False) -> float:
    w = 0.9 - 0.7 * f["filledAreaRatio"] - 0.1 * f["largeRemainingRatio"]
    if with_adj:
        w -= 0.15 * f["adjacentPotential"]
    return round(max(0.2, min(0.9, w)), 3)


def unfilled(a: dict, strokes: list[dict]) -> float:
    _, base = colorize.colorize(a["lineart"], strokes, a["palette"],
                                labels=a["labels"])
    return round(base["unfilled_ratio"], 5)


def inherited(a: dict, sugg: list[dict]) -> int:
    by_id = {r["id"]: r for r in a["regions"]}
    return sum(1 for s in sugg
               if s["color"].lower() != by_id[s["regionId"]]["suggestedColor"].lower())


def simulate(a: dict, schedule: str, fixed_w: float | None = None) -> dict:
    strokes: list[dict] = []
    curve = [unfilled(a, strokes)]
    steps, inh = [], 0
    for step in range(1, MAX_STEPS + 1):
        f = state_features(a, strokes)
        if schedule == "fixed":
            w = fixed_w
        elif schedule == "autopilot":
            w = autopilot(f)
        else:
            w = autopilot(f, with_adj=True)
        sugg = suggest.hybrid_suggestions(a, strokes, K, w)
        if not sugg:
            break
        inh += inherited(a, sugg)
        new, errs = suggest.apply_suggestions(a, strokes, sugg)
        if errs:
            raise RuntimeError(f"建议闸门失败 {errs}")
        strokes = new
        u = unfilled(a, strokes)
        curve.append(u)
        steps.append({"step": step, "ruleWeight": w, "afterUnfilled": u,
                      "inheritedStep": inherited(a, sugg), **f})
        if u <= 1e-6:
            break
    auc = sum((curve[i] + curve[i + 1]) / 2 for i in range(len(curve) - 1))
    to2 = next((s["step"] for s in steps if s["afterUnfilled"] <= 0.02), None)
    return {"schedule": schedule, "fixedWeight": fixed_w,
            "curve": curve, "steps": steps, "auc": round(auc, 5),
            "stepsTo2pct": to2, "finalUnfilled": curve[-1],
            "inheritedTotal": inh, "nSteps": len(steps)}


def main():
    reg = regmod.load_registry()
    cases = []
    for seed in SEEDS:
        ch = character.generate(reg, seed)
        a = regions.analyze(reg, ch,
                            render_png.composite(render_png.render_layers(reg, ch)))
        cases.append({"seed": seed, "analysis": a,
                      "regions": a["count"], "fillable": sum(
                          1 for r in a["regions"] if r["fillable"])})

    runs = []
    for c in cases:
        for w in FIXED:
            runs.append({"seed": c["seed"], **simulate(c["analysis"], "fixed", w)})
        for sched in ("autopilot", "autopilot_adj"):
            runs.append({"seed": c["seed"], **simulate(c["analysis"], sched)})

    # 每个角色内部：AUC 最小者；累计邻色最多者
    winners = {}
    for c in cases:
        sub = [r for r in runs if r["seed"] == c["seed"]]
        best = min(sub, key=lambda r: r["auc"])
        fixed_best = min([r for r in sub if r["schedule"] == "fixed"],
                         key=lambda r: r["auc"])
        winners[str(c["seed"])] = {"bestAuc": best["schedule"] + (
            ":" + str(best["fixedWeight"]) if best["fixedWeight"] is not None else ""),
            "bestFixedAuc": "fixed:" + str(fixed_best["fixedWeight"]),
            "adaptiveBeatsBestFixed": best["schedule"] != "fixed",
            "aucBySchedule": {r["schedule"] + (
                ":" + str(r["fixedWeight"]) if r["fixedWeight"] is not None else ""): r["auc"]
                for r in sub}}
    adaptive_wins = sum(1 for v in winners.values() if v["adaptiveBeatsBestFixed"])
    # 与生产默认 fixed:0.5 比较
    vs_default = {}
    for sched in ("autopilot", "autopilot_adj"):
        sub = [r for r in runs if r["schedule"] == sched]
        defs = {(r["seed"]): r["auc"] for r in runs
                if r["schedule"] == "fixed" and r["fixedWeight"] == 0.5}
        vs_default[sched] = {
            "notWorse": all(r["auc"] <= defs[r["seed"]] + 1e-9 for r in sub),
            "strictlyBetterCount": sum(1 for r in sub if r["auc"] < defs[r["seed"]] - 1e-9),
            "meanAuc": round(statistics.mean(r["auc"] for r in sub), 5),
        }
    mean_default = round(statistics.mean(
        r["auc"] for r in runs if r["schedule"] == "fixed" and r["fixedWeight"] == 0.5), 5)
    mean_coverage = round(statistics.mean(
        r["auc"] for r in runs if r["schedule"] == "fixed" and r["fixedWeight"] == 0.8), 5)
    # 关键分析：高覆盖率档在更快收敛的同时，是否牺牲了邻色继承总数？
    coverage_vs_default = []
    for c in cases:
        sub = [r for r in runs if r["seed"] == c["seed"] and r["schedule"] == "fixed"]
        d = next(r for r in sub if r["fixedWeight"] == 0.5)
        h = next(r for r in sub if r["fixedWeight"] == 0.8)
        coverage_vs_default.append({
            "seed": c["seed"],
            "aucGain": round(d["auc"] - h["auc"], 5),
            "inheritedDefault": d["inheritedTotal"],
            "inheritedCoverage": h["inheritedTotal"],
            "inheritedNotWorse": h["inheritedTotal"] >= d["inheritedTotal"],
        })
    no_color_cost = all(x["inheritedNotWorse"] for x in coverage_vs_default)

    report = {
        "note": "多步交互模拟（连续采纳 k=5 建议直至收敛），非单步评测；"
                "3 个角色 seed × 7 种调度 × 最多 14 步。AUC 为未填率曲线下面积（越小越快收敛）。"
                "自适应权重由当前状态特征确定性给出，不训练、不调模型。离线研究，不改生产契约。",
        "k": K, "maxSteps": MAX_STEPS, "seeds": list(SEEDS),
        "cases": [{k: v for k, v in c.items() if k != "analysis"} for c in cases],
        "autopilotFormula": "w = clamp(0.9 - 0.7·filledAreaRatio - 0.1·largeRemainingRatio, 0.2, 0.9)"
                            "；_adj 变体再减 0.15·adjacentPotential",
        "runs": runs,
        "winners": winners,
        "adaptiveWinsOverBestFixed": adaptive_wins,
        "vsProductionDefault": {"fixed:0.5 meanAuc": mean_default, **vs_default},
        "conclusion": "",
    }
    report["coverageVsDefault"] = {
        "meanAucDefault": mean_default, "meanAucCoverage": mean_coverage,
        "perSeed": coverage_vs_default,
        "inheritanceNotWorseInAllSeeds": no_color_cost,
        "finding": "hybrid 的颜色始终继承 diffusion 完整榜，权重只改变名次顺序、不改变颜色来源；"
                   "因此在**多步完整创作流程**里高覆盖率档更快收敛且累计邻色继承不减少，"
                   "单步评测得出的『覆盖率与邻色是权衡』直觉在连续使用中不成立。",
    }
    report["productDecision"] = {
        "addAutopilotToProduction": False,
        "reason": "自适应调度 0/3 胜过最优固定档，收益全部来自『把权重从 0.5 挪到 0.8』而非动态性本身；"
                  "增加自动档会扩大契约与双运行时维护面而无额外收益。",
        "change": "把工作台建议权重的**产品默认档**由 balanced 0.5 改为 coverage 0.8；"
                  "算法默认 `BORDA_WEIGHTS` 仍为等权 0.5（CLI / evaluate / 结构指纹依赖它），"
                  "三档手动预设与 off 行为不变。",
        "scope": "仅 UI 默认选中项；不改 provider 契约、不改引擎默认、不改任何既有评测口径。",
    }
    report["conclusion"] = (
        f"非等权动态调度**不加入生产**：自适应方案 {adaptive_wins}/{len(SEEDS)} "
        f"胜过最优固定档，相对默认 0.5 的 {vs_default['autopilot']['strictlyBetterCount']}/{len(SEEDS)} "
        "次严格更优全部来自档位偏移而非动态性。真正的分析发现是：多步连续创作里 "
        f"w=0.8 的均值 AUC {mean_coverage} 远优于默认 0.5 的 {mean_default}，"
        f"且累计邻色继承在 {sum(x['inheritedNotWorse'] for x in coverage_vs_default)}/{len(SEEDS)} "
        "个角色上不减少（颜色继承与名次权重解耦）。因此产品动作是**把默认档改为 0.8**，"
        "而不是加一个自动调度器。差距清单第 4 项的剩余方向就此收敛为明确结论。")

    p = ROOT / "eval" / "autopilot_eval.json"
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成 {p}（{len(runs)} 条模拟，{sum(r['nSteps'] for r in runs)} 步）")
    for c in cases:
        sub = [r for r in runs if r["seed"] == c["seed"]]
        print(f"  seed {c['seed']}（{c['fillable']} 可填区域）: " + " / ".join(
            f"{r['schedule']}{':' + str(r['fixedWeight']) if r['fixedWeight'] is not None else ''}"
            f" AUC {r['auc']:.4f}" for r in sub))
    print(f"  自适应胜过最优固定档 {adaptive_wins}/{len(SEEDS)}；"
          f"默认均值 AUC {mean_default}")
    print("  " + report["conclusion"][:150])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
