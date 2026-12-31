"""闭合区域分析：区域高亮、笔触吸附、智能填充建议、相邻区域扩展。

对应报告发现：规则上色的漏色率主要取决于「笔触是否命中正确的连通域」，
而非模型能力。本模块把「区域高亮预览 + 笔触吸附 + 一键填充相邻区域」
做成确定性 API，供 CLI 与 Web 交互层共用。
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from . import colorize as cz


def analyze(reg: dict, ch: dict, comp: Image.Image, min_area: int = 200) -> dict:
    """返回每个可填区域的几何、代表点、建议色与是否达到可填面积门槛。"""
    la = cz.extract_lineart(comp)
    labels, n = cz.flood_regions(la)
    arr = np.asarray(comp.convert("RGB"))
    palette = sorted({v.lower() for v in ch["colors"].values()})
    regions = []
    for rid in range(n):
        ys, xs = np.where(labels == rid)
        if len(xs) == 0:
            continue
        mean = arr[labels == rid].mean(axis=0)
        color = min(palette, key=lambda p: sum(
            (int(p[i:i + 2], 16) - float(v)) ** 2 for i, v in zip((1, 3, 5), mean)))
        regions.append({
            "id": rid,
            "area": int(len(xs)),
            "bbox": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())],
            "centroid": [float(xs.mean()), float(ys.mean())],
            "representative": [int(xs[len(xs) // 2]), int(ys[len(ys) // 2])],
            "suggestedColor": color,
            "fillable": len(xs) >= min_area,
        })
    regions.sort(key=lambda r: -r["area"])
    return {"lineart": la, "labels": labels, "palette": palette,
            "regions": regions, "minArea": min_area, "count": n,
            "w": labels.shape[1], "h": labels.shape[0],
            "noiseRegions": sum(1 for r in regions if not r["fillable"])}


def snap(analysis: dict, x: float, y: float) -> dict | None:
    """把用户笔触吸附到命中的连通域；落在线上则吸附到最近的可填区域。"""
    labels = analysis["labels"]
    h, w = labels.shape
    ix, iy = int(round(x)), int(round(y))
    if 0 <= ix < w and 0 <= iy < h:
        rid = int(labels[iy, ix])
        if rid >= 0:
            r = next((r for r in analysis["regions"] if r["id"] == rid), None)
            if r:
                return {**r, "snapped": (ix, iy) != tuple(r["representative"]),
                        "fromLine": False}
    # 落在线上或画布外：按质心距离找最近的可填区域
    cands = [r for r in analysis["regions"] if r["fillable"]]
    if not cands:
        return None
    best = min(cands, key=lambda r: (r["centroid"][0] - ix) ** 2 + (r["centroid"][1] - iy) ** 2)
    return {**best, "snapped": True, "fromLine": True}


def auto_strokes(analysis: dict, k: int | None = None, min_area: int | None = None) -> list[dict]:
    """智能填充建议：按面积取前 k 个区域，颜色吸附到受控色板。"""
    limit = min_area if min_area is not None else analysis["minArea"]
    cands = [r for r in analysis["regions"] if r["area"] >= limit]
    if k is not None:
        cands = cands[:k]
    return [{"x": r["representative"][0], "y": r["representative"][1],
             "color": r["suggestedColor"], "regionId": r["id"]} for r in cands]


def adjacent(analysis: dict, region_id: int, limit: int = 8, radius: int = 3,
             fillable_only: bool = True) -> list[int]:
    """与指定区域接壤的区域，用于「填充相邻区域」。

    线稿闭运算后线宽约 2–3 px，两个可填区域之间隔着线像素，
    直接做 4 邻域扫描会恒为空；因此先把区域 mask 膨胀 radius 次跨越线宽，
    再取落入的其它区域 id。
    """
    labels = analysis["labels"]
    grown = labels == region_id
    if not grown.any():
        return []
    for _ in range(radius):
        g = grown.copy()
        g[1:, :] |= grown[:-1, :]
        g[:-1, :] |= grown[1:, :]
        g[:, 1:] |= grown[:, :-1]
        g[:, :-1] |= grown[:, 1:]
        grown = g
    border = {int(v) for v in labels[grown] if v >= 0 and v != region_id}
    by_area = {r["id"]: r["area"] for r in analysis["regions"]}
    if fillable_only:
        border = {rid for rid in border if by_area.get(rid, 0) >= analysis["minArea"]}
    return sorted(border, key=lambda rid: (-by_area.get(rid, 0), rid))[:limit]


def pixel_index(labels: np.ndarray, count: int) -> dict:
    """构建 CSR 区域像素索引：一次扫描，之后笔触只需遍历所属区域像素。

    返回 {"offsets": [count+1], "indices": [可填像素总数]}；
    indices[offsets[rid]:offsets[rid+1]] 即该区域所有 p = y*w + x。
    用于消除「每次笔触都全图重算 colorize」的开销（1024px 优化）。
    """
    flat = labels.ravel()
    valid = flat >= 0
    order = np.argsort(flat[valid], kind="stable")
    pixels = np.flatnonzero(valid)[order]
    rids = flat[pixels]
    offsets = np.searchsorted(rids, np.arange(count + 1)).astype(np.int32)
    return {"offsets": offsets.tolist(), "indices": pixels.astype(np.int32).tolist(),
            "count": count, "pixels": int(len(pixels))}


def paint_incremental(index: dict, w: int, h: int, region_colors: dict[int, str],
                      line_rgb=(59, 51, 64), bg=(255, 255, 255)) -> np.ndarray:
    """按区域索引增量写色：只改给定区域的像素，不扫描整幅画布。

    base = 线像素 line_rgb、其余 bg；region_colors 的 rid 会被写入指定色。
    与 colorize 全量结果逐像素一致（同样遵循「同区域最后一笔生效」）。
    """
    from .colorize import _hex_rgb
    out = np.zeros((h, w, 3), dtype=np.uint8)
    out[:] = bg
    flat = out.reshape(-1, 3)
    indices = np.asarray(index["indices"], dtype=np.int32)
    offsets = np.asarray(index["offsets"], dtype=np.int32)
    covered = np.zeros(w * h, dtype=bool)
    covered[indices] = True
    flat[~covered] = line_rgb  # 未被任何连通域覆盖的像素即闭合边界
    for rid, color in region_colors.items():
        if 0 <= rid < index["count"]:
            flat[indices[offsets[rid]:offsets[rid + 1]]] = _hex_rgb(color)
    return out


def highlight(analysis: dict, selected: set[int] | None = None) -> Image.Image:
    """区域高亮预览：可填区域淡色编号底，选中区域描边，碎区标灰。"""
    labels = analysis["labels"]
    h, w = labels.shape
    rng = np.random.default_rng(7)
    out = np.full((h, w, 3), 255, dtype=np.uint8)
    for r in analysis["regions"]:
        m = labels == r["id"]
        if r["fillable"]:
            tone = rng.integers(205, 246, 3)
            out[m] = tone
        else:
            out[m] = (225, 225, 228)
    out[labels < 0] = (59, 51, 64)
    img = Image.fromarray(out, mode="RGB")
    d = ImageDraw.Draw(img)
    selected = selected or set()
    for r in analysis["regions"]:
        if r["id"] in selected:
            x1, y1, x2, y2 = r["bbox"]
            d.rectangle([x1, y1, x2, y2], outline=(255, 80, 110), width=2)
        if r["fillable"] and r["area"] > 1500:
            cx, cy = r["centroid"]
            d.text((cx - 6, cy - 5), str(r["id"]), fill=(90, 80, 100))
    return img
