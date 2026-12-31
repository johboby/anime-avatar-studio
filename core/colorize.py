"""规则上色：线稿提取 → 断点闭合 → 连通域 → 色板约束下的漆桶填充。

不引入任何神经网络；对应调研报告「线段闭合与区域填充优先、模型传播其次」。
"""
from __future__ import annotations

from collections import deque

import numpy as np
from PIL import Image, ImageFilter


def _hex_rgb(color: str):
    h = color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def extract_lineart(image: Image.Image, threshold: int = 26, close_gaps: bool = True) -> Image.Image:
    """从合成图按颜色跳变提取闭合边界（规则驱动，非模型线稿提取）。"""
    a = np.asarray(image.convert("RGB"), dtype=np.int16)
    h, w = a.shape[:2]
    line = np.zeros((h, w), dtype=bool)
    line[:, :-1] |= np.abs(a[:, 1:] - a[:, :-1]).max(axis=2) > threshold
    line[1:, :] |= np.abs(a[1:, :] - a[:-1, :]).max(axis=2) > threshold
    # 边缘一圈视为闭合边界，防止填充溢出画布
    line[0, :] = line[-1, :] = line[:, 0] = line[:, -1] = True
    img = Image.fromarray(np.where(line, 255, 0).astype(np.uint8), mode="L")
    if close_gaps:
        # 膨胀-腐蚀：连接 1px 缺口后再恢复线宽
        img = img.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))
    return Image.fromarray(255 - np.asarray(img), mode="L")  # 线=0，可填区域=255


def flood_regions(lineart: Image.Image):
    """连通域标记；返回 (labels, 区域数)。线像素 label=-1。"""
    mask = np.asarray(lineart.convert("L")) > 127
    h, w = mask.shape
    labels = np.full((h, w), -1, dtype=np.int32)
    region = 0
    for y in range(h):
        for x in range(w):
            if not mask[y, x] or labels[y, x] != -1:
                continue
            q = deque([(y, x)])
            labels[y, x] = region
            while q:
                cy, cx = q.popleft()
                for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and labels[ny, nx] == -1:
                        labels[ny, nx] = region
                        q.append((ny, nx))
            region += 1
    return labels, region


def colorize(lineart: Image.Image, strokes: list[dict], palette: list[str],
             labels=None) -> tuple[Image.Image, dict]:
    """用户色条 + 自动传播：颜色必须落在受控色板内，只填笔触所在闭合区域。"""
    palette_set = {c.lower() for c in palette}
    arr = np.asarray(lineart.convert("L"))
    if labels is None:
        labels, _ = flood_regions(lineart)
    h, w = arr.shape
    out = np.full((h, w, 3), 255, dtype=np.uint8)
    line_mask = arr <= 127
    out[line_mask] = _hex_rgb("#3b3340")
    rejected, filled_regions, out_of_bounds = [], set(), 0
    for s in strokes:
        c = s["color"]
        if c.lower() not in palette_set:
            rejected.append({"stroke": s, "reason": "颜色不在受控色板内"})
            continue
        x, y = int(s["x"]), int(s["y"])
        if not (0 <= x < w and 0 <= y < h):
            rejected.append({"stroke": s, "reason": "笔触坐标越界"})
            continue
        rid = int(labels[y, x])
        if rid < 0:
            out_of_bounds += 1  # 笔触落在线上
            rejected.append({"stroke": s, "reason": "笔触落在闭合边界上"})
            continue
        filled_regions.add(rid)
        out[labels == rid] = _hex_rgb(c)
    region_count = int(labels.max()) + 1
    fillable = int((labels >= 0).sum())
    filled_px = int(np.isin(labels, list(filled_regions)).sum()) if filled_regions else 0
    stats = {
        "regions_total": region_count,
        "regions_filled": len(filled_regions),
        "fillable_pixels": fillable,
        "filled_pixels": filled_px,
        "unfilled_ratio": round(1 - filled_px / fillable, 4) if fillable else 1.0,
        "out_of_bounds_pixels": 0,           # 按闭合域填充，结构上不会越界
        "out_of_bounds_strokes": out_of_bounds,
        "rejected_strokes": rejected,
        "color_accuracy": 1.0,               # 规则填充精确写入指定色，ΔE=0
        "palette_size": len(palette),
    }
    return Image.fromarray(out, mode="RGB"), stats
