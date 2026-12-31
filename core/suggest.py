"""上色「建议位」：可插拔的候选建议接口 + 纯规则基线实现。

对应报告阶段二硬要求：B 类模型只处理「建议、补全」等局部任务，
**模型关闭时主流程必须仍可用**。本模块把建议位做成数据契约：
provider 只产出候选，经色板校验与用户确认后才落笔；
`colorize` 主流程完全不依赖 provider。

当前提供 `rule` 基线（确定性、无神经网络）；若将来接入 ONNX 小模型，
只需实现同样签名的 provider 并把 `source` 标为模型名，评测口径不变。
"""
from __future__ import annotations

import math
from typing import Callable

from . import colorize as cz, regions

PROVIDERS = ("off", "rule", "diffusion", "hybrid")
RULE_SOURCE = "rule-based/v1"
DIFFUSION_SOURCE = "diffusion/v1"
HYBRID_SOURCE = "hybrid-borda/v1"
BORDA_WEIGHTS = {"rule": 0.5, "diffusion": 0.5}
HYBRID_PRESETS = {"coverage": 0.8, "balanced": 0.5, "neighbor": 0.2}
"""Borda 权重预设值＝rule 榜权重（diffusion 为 1-该值）；仅作 UI/评测档位，
不写死进算法——`hybrid_suggestions` 接受任意归一化权重。"""


def normalize_weights(weights=None) -> dict:
    """把 None / 标量（rule 权重）/ dict 统一成 {'rule': w, 'diffusion': 1-w}。

    标量按 rule 榜权重解释；dict 按两榜权重之和归一化。
    越界与非有限值一律抛错，避免把非法权重悄悄带进生产候选。
    """
    import math
    if weights is None:
        return dict(BORDA_WEIGHTS)
    if isinstance(weights, (int, float)):
        w = float(weights)
    elif isinstance(weights, dict):
        r, d = float(weights.get("rule", 0)), float(weights.get("diffusion", 0))
        if r + d <= 0:
            raise ValueError("Borda 权重之和必须为正")
        w = r / (r + d)
    else:
        raise TypeError("Borda 权重须为标量或 dict")
    if not math.isfinite(w) or not (0.0 <= w <= 1.0):
        raise ValueError("rule 榜权重须落在 [0,1]")
    return {"rule": w, "diffusion": 1.0 - w}


def _hex_rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _filled_regions(analysis: dict, strokes: list[dict]) -> set[int]:
    labels = analysis["labels"]
    h, w = labels.shape
    out = set()
    for s in strokes:
        x, y = int(round(s["x"])), int(round(s["y"]))
        if 0 <= x < w and 0 <= y < h:
            rid = int(labels[y, x])
            if rid >= 0:
                out.add(rid)
    return out


def _adjacency_scores(analysis: dict, filled: set[int]) -> dict[int, int]:
    """未填区域与已填区域接壤的次数（膨胀跨线宽）。"""
    score: dict[int, int] = {}
    for rid in filled:
        for nb in regions.adjacent(analysis, rid, limit=64, radius=3):
            if nb not in filled:
                score[nb] = score.get(nb, 0) + 1
    return score


def rule_suggestions(analysis: dict, strokes: list[dict], k: int = 5) -> list[dict]:
    """规则基线：面积优先 + 邻接已填区域优先 + 色板多样性微调。

    返回候选建议，不改动 analysis / strokes。每项含
    {regionId, x, y, color, confidence, source, reason}。
    """
    filled = _filled_regions(analysis, strokes)
    adj = _adjacency_scores(analysis, filled)
    used_colors = {s["color"].lower() for s in strokes}
    palette = analysis["palette"]
    # 归一化基准取「当前候选区域」的最大面积，避免超大背景区把面积项整体压平
    cand_regions = [r for r in analysis["regions"] if r["fillable"] and r["id"] not in filled]
    max_area = max((r["area"] for r in cand_regions), default=1)
    cands = []
    for r in analysis["regions"]:
        rid = r["id"]
        if not r["fillable"] or rid in filled:
            continue
        # 未填率按像素计，故面积项用线性（log 会压缩差异、劣于随机基线）；
        # 邻接与色距只作同量级区域的微调，保持「建议位」的可解释性。
        area_term = r["area"] / max_area
        adj_term = min(1.0, adj.get(rid, 0) / 3.0)
        # 与已用颜色距离越远越优先，避免整幅只有一两种色
        c = _hex_rgb(r["suggestedColor"])
        if used_colors:
            dists = [sum((a - b) ** 2 for a, b in zip(c, _hex_rgb(u))) for u in used_colors]
            div = min(1.0, min(dists) ** 0.5 / 255.0)
        else:
            div = 0.5
        score = 0.90 * area_term + 0.07 * adj_term + 0.03 * div
        cands.append({
            "regionId": rid, "x": r["representative"][0], "y": r["representative"][1],
            "color": r["suggestedColor"],
            "confidence": round(min(1.0, score), 4),
            "source": RULE_SOURCE,
            "reason": f"面积 {r['area']}px / 接壤已填 {adj.get(rid, 0)} 次 / 色距 {div:.2f}",
        })
    cands.sort(key=lambda s: (-s["confidence"], s["regionId"]))
    return cands[:k] if k is not None and k >= 0 else cands


def _region_graph(analysis: dict) -> dict[int, list[int]]:
    """区域邻接图：只在可填区域之间连边（等价于 Delaunay Painting 的
    region adjacency graph，但线段来自我们的连通域膨胀判定）。"""
    valid = {r["id"] for r in analysis["regions"] if r["fillable"]}
    g: dict[int, set[int]] = {rid: set() for rid in valid}
    for rid in sorted(valid):
        for nb in regions.adjacent(analysis, rid, limit=64, radius=3):
            if nb in valid and nb != rid:
                g[rid].add(nb)
                g[nb].add(rid)   # 显式对称，避免依赖 adjacent 的对称性
    return {rid: sorted(nbs) for rid, nbs in g.items()}


def diffusion_suggestions(analysis: dict, strokes: list[dict], k: int = 5) -> list[dict]:
    """颜色扩散建议（非深度学习）：从已落笔区域出发，沿区域邻接图做
    3 跳衰减传播，优先把颜色补到**已填区域附近的小区域**。

    借鉴 Delaunay Painting 的 Color_Strength / Edge_Flow 与 Levin 式
    「颜色等于邻域加权平均」思想，但只在离散区域图上做确定性多数投票，
    不求解线性系统、不调用任何模型。零起点时退化为按面积排序。
    """
    filled = _filled_regions(analysis, strokes)
    by_id = {r["id"]: r for r in analysis["regions"]}
    valid = [r for r in analysis["regions"] if r["fillable"]]
    max_area = max((r["area"] for r in valid), default=1)
    # rid → 来源色：同区域多笔以最后一笔为准（与 apply_suggestions 覆盖语义一致）
    color_of: dict[int, str] = {}
    for s in strokes:
        x, y = int(round(s["x"])), int(round(s["y"]))
        rid = int(analysis["labels"][y, x])
        if rid >= 0:
            color_of[rid] = s["color"].lower()
    graph = _region_graph(analysis) if filled else {}
    # strength: rid → (强度, 跳数, 来源色)，多来源时取强度大者、平票取色字典序小者
    strength: dict[int, tuple[float, int, str]] = {}
    frontier = [(rid, 1.0, 0, color_of[rid]) for rid in sorted(filled) if rid in color_of]
    for rid, st, hop, col in frontier:
        old = strength.get(rid)
        cand = (st, hop, col)
        if old is None or cand > old:
            strength[rid] = cand
    for _ in range(3):
        nxt = []
        for rid, st, hop, col in frontier:
            for nb in graph.get(rid, []):
                if nb in filled:
                    continue
                ns, nh, nc = st * 0.5, hop + 1, col
                old = strength.get(nb)
                cand = (ns, nh, nc)
                if old is None or cand > old:
                    strength[nb] = cand
                    nxt.append((nb, ns, nh, nc))
        frontier = nxt
    cands = []
    for r in valid:
        rid = r["id"]
        if rid in filled:
            continue
        st, hop, col = strength.get(rid, (0.0, 99, r["suggestedColor"].lower()))
        small = 1.0 - r["area"] / max_area
        degree = len(graph.get(rid, []))
        score = 0.60 * st + 0.30 * small + 0.10 * min(1.0, degree / 8.0)
        cands.append({
            "regionId": rid, "x": r["representative"][0], "y": r["representative"][1],
            "color": col,
            "confidence": round(min(1.0, score), 4),
            "source": DIFFUSION_SOURCE,
            "reason": f"扩散强度 {st:.3f} / {hop} 跳 / 面积 {r['area']}px / 邻接度 {degree}",
        })
    cands.sort(key=lambda s: (-s["confidence"], s["regionId"]))
    return cands[:k] if k is not None and k >= 0 else cands


def hybrid_suggestions(analysis: dict, strokes: list[dict], k: int = 5,
                       weights=None) -> list[dict]:
    """Borda 秩聚合融合：把 rule（面积优先）与 diffusion（邻近小区域优先）
    两张完整候选榜按名次积分相加，得到兼顾两种目标的确定性第三榜。

    依据 Borda count 的「多策略取长补短」思想；与文献差异如实说明：
    - 只用两张榜、等权 0.5/0.5，未上榜候选得 0 分（非「剩余点均分」变体）；
    - 颜色取 diffusion 榜的继承邻色，因此融合榜既有大区域排序收益，
      也保留「邻近色传给小区域」的能力；
    - 平票用 (-Borda, -面积, regionId) 打破，保证跨运行时可复现。
    """
    W = normalize_weights(weights)
    rule_list = rule_suggestions(analysis, strokes, None)
    diff_list = diffusion_suggestions(analysis, strokes, None)
    by_id = {r["id"]: r for r in analysis["regions"]}
    m = max(len(rule_list), len(diff_list), 1)
    rank: dict[int, dict[str, int]] = {}
    for name, lst in (("rule", rule_list), ("diffusion", diff_list)):
        for pos, s in enumerate(lst):
            rank.setdefault(s["regionId"], {})[name] = pos
    color_of = {s["regionId"]: s["color"] for s in diff_list}
    cands = []
    for rid in sorted(rank):
        r = by_id[rid]
        rr = rank[rid].get("rule")
        dr = rank[rid].get("diffusion")
        # 名次积分：榜首得 m 分，末位得 1 分，未上榜 0 分
        score = (W["rule"] * (m - rr if rr is not None else 0)
                 + W["diffusion"] * (m - dr if dr is not None else 0))
        best = 2 * m * max(W.values())
        cands.append({
            "regionId": rid, "x": r["representative"][0], "y": r["representative"][1],
            "color": color_of.get(rid, r["suggestedColor"]),
            "confidence": round(min(1.0, score / best), 4),
            "source": HYBRID_SOURCE,
            "reason": f"Borda {score:.1f}（权重 {W['rule']:.2f}/{W['diffusion']:.2f}；"
                      f"rule 第 {rr + 1 if rr is not None else '-'} / "
                      f"diffusion 第 {dr + 1 if dr is not None else '-'}）· 面积 {r['area']}px",
        })
    cands.sort(key=lambda s: (-s["confidence"], -by_id[s["regionId"]]["area"], s["regionId"]))
    return cands[:k] if k is not None and k >= 0 else cands


PROVIDER_FNS = {"rule": rule_suggestions, "diffusion": diffusion_suggestions,
                "hybrid": hybrid_suggestions}


def suggest(analysis: dict, strokes: list[dict], k: int = 5,
            provider: str | Callable = "rule", weights=None) -> list[dict]:
    """统一入口。`provider="off"` 返回空列表（主流程照常可用）。
    `weights` 仅对 hybrid 生效，作为同签名第四参数保持 provider 契约不变。"""
    if provider == "off" or provider is None:
        return []
    if provider == "hybrid":
        return hybrid_suggestions(analysis, strokes, k, weights)
    fn = PROVIDER_FNS[provider] if isinstance(provider, str) else provider
    return fn(analysis, strokes, k)


def validate_suggestions(analysis: dict, suggestions: list[dict]) -> list[str]:
    """建议位的色板与坐标闸门：非法建议一律不得落笔。"""
    errs = []
    palette = {c.lower() for c in analysis["palette"]}
    w, h = analysis["labels"].shape[1], analysis["labels"].shape[0]
    by_id = {r["id"]: r for r in analysis["regions"]}
    for s in suggestions:
        if s["color"].lower() not in palette:
            errs.append(f'区域 {s["regionId"]} 建议色 {s["color"]} 不在受控色板内')
        if s["regionId"] not in by_id:
            errs.append(f'未知区域 {s["regionId"]}')
        x, y = int(s["x"]), int(s["y"])
        if not (0 <= x < w and 0 <= y < h):
            errs.append(f'区域 {s["regionId"]} 代表点越界')
    return errs


def apply_suggestions(analysis: dict, strokes: list[dict],
                      suggestions: list[dict]) -> tuple[list[dict], list[str]]:
    """把候选建议转成合法笔触（同区域覆盖旧笔触），返回 (新笔触, 拒绝原因)。"""
    errs = validate_suggestions(analysis, suggestions)
    if errs:
        return list(strokes), errs
    labels = analysis["labels"]
    out = [s for s in strokes
           if not any(int(labels[int(round(s["y"])), int(round(s["x"]))]) == t["regionId"]
                      for t in suggestions)]
    for t in suggestions:
        out.append({"x": t["x"], "y": t["y"], "color": t["color"],
                    "regionId": t["regionId"], "source": t.get("source", RULE_SOURCE)})
    return out, []


def evaluate(analysis: dict, strokes: list[dict], k: int = 5,
             provider: str | Callable = "rule", seed: int = 7,
             weights=None) -> dict:
    """量化建议收益：规则建议 vs 等数量随机可填区域，对比未填率。"""
    import random
    palette = analysis["palette"]
    base_img, base = cz.colorize(analysis["lineart"], strokes, palette,
                                 labels=analysis["labels"])
    sugg = suggest(analysis, strokes, k, provider, weights)
    new_strokes, errs = apply_suggestions(analysis, strokes, sugg)
    _, after = cz.colorize(analysis["lineart"], new_strokes, palette,
                           labels=analysis["labels"])
    filled = _filled_regions(analysis, strokes)
    cands = [r for r in analysis["regions"] if r["fillable"] and r["id"] not in filled]
    rnd = random.Random(seed)
    pick = rnd.sample(cands, min(k, len(cands))) if cands else []
    rand_strokes, _ = apply_suggestions(analysis, strokes, [
        {"regionId": r["id"], "x": r["representative"][0], "y": r["representative"][1],
         "color": r["suggestedColor"], "source": "random-baseline"} for r in pick])
    _, rand = cz.colorize(analysis["lineart"], rand_strokes, palette,
                          labels=analysis["labels"])
    return {
        "provider": provider if isinstance(provider, str) else getattr(provider, "__name__", "callable"),
        "weights": normalize_weights(weights) if provider == "hybrid" else None,
        "k": k, "beforeUnfilled": base["unfilled_ratio"],
        "afterUnfilled": after["unfilled_ratio"],
        "randomBaselineUnfilled": rand["unfilled_ratio"],
        "improvement": round(base["unfilled_ratio"] - after["unfilled_ratio"], 4),
        "gainOverRandom": round(rand["unfilled_ratio"] - after["unfilled_ratio"], 4),
        "suggestionErrors": errs,
        "suggestions": sugg,
    }
