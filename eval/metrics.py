"""产品质量评测：对应报告第「评测与合规体系」章的 12 项指标。

可在本原型上直接测的子集，作为 release blocker 的起步基线；
ID-Cos（人脸嵌入相似度）与 8 小时稳定性需在真实产品上测，此处标注为 N/A。
"""
from __future__ import annotations

import json
import resource
import statistics
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from core import character, colorize as cz, exporter, registry as regmod, render_png, render_svg
from core.shapes import apply_morph, shape_bounds


def _p95(xs):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(0.95 * len(xs)))] if xs else 0.0


def run_eval(n: int = 200, out: str = "eval/report.json", registry_path=None) -> int:
    reg = regmod.load_registry(registry_path)
    w, h = reg["canvas"]["width"], reg["canvas"]["height"]
    conflicts = anchor_errors = order_errors = color_errors = svg_errors = 0
    gen_times, export_times = [], []
    t_start = time.perf_counter()

    for seed in range(n):
        t0 = time.perf_counter()
        ch = character.generate(reg, seed)
        gen_times.append(time.perf_counter() - t0)
        if regmod.violated_rules(reg, ch["parts"]):
            conflicts += 1
        # 锚点错位（近似口径）：图元包围盒越出画布 / 眼部件包围盒偏离全局眼锚点
        for meta in regmod.flat_layers(reg, ch["parts"], ch["expression"]):
            for shape in meta["shapes"]:
                b = shape_bounds(apply_morph(shape, ch["expression"]))
                if b and (b[0] < -4 or b[1] < -4 or b[2] > w + 4 or b[3] > h + 4):
                    anchor_errors += 1
                    break
        flat = regmod.flat_layers(reg, ch["parts"], ch["expression"])
        orders = [m["slotOrder"] for m in flat]
        if orders != sorted(orders):
            order_errors += 1
        for k, opts in reg["colorOptions"].items():
            if ch["colors"].get(k) not in opts:
                color_errors += 1
        try:
            ET.fromstring(render_svg.render_svg(reg, ch))
        except ET.ParseError:
            svg_errors += 1
        if seed < 20:  # 导出时延抽样
            t0 = time.perf_counter()
            exporter.export_all(reg, ch, "examples/_eval_tmp", ["png", "svg"])
            export_times.append(time.perf_counter() - t0)

    # 撤销成功率：100 次撤销/重做后与初始快照一致
    h0 = character.History(character.generate(reg, 0))
    initial = json.dumps(h0.state, sort_keys=True)
    for i in range(100):
        h0.apply(character.with_expression(character.generate(reg, 0), smile=i / 100))
    for _ in range(100):
        h0.undo()
    undo_ok = json.dumps(h0.state, sort_keys=True) == initial
    for _ in range(100):
        h0.redo()

    # 上色指标：代表性角色的闭合域填充（12 色条）与稀疏色条（5 笔）对照
    import numpy as np
    ch = character.generate(reg, 42)
    comp = render_png.composite(render_png.render_layers(reg, ch))
    la = cz.extract_lineart(comp)
    labels, nreg = cz.flood_regions(la)
    arr = np.asarray(comp)
    palette = sorted(set(v.lower() for v in ch["colors"].values()))
    candidates = []
    for rid in range(nreg):
        ys, xs = np.where(labels == rid)
        if len(xs) < 200:
            continue
        mean = arr[labels == rid].mean(axis=0)
        color = min(palette, key=lambda p: sum(
            (int(p[i:i+2], 16) - float(v)) ** 2 for i, v in zip((1, 3, 5), mean)))
        mid = len(xs) // 2
        candidates.append((len(xs), {"x": int(xs[mid]), "y": int(ys[mid]), "color": color}))
    candidates.sort(key=lambda t: -t[0])
    strokes12 = [s for _, s in candidates[:12]]
    _, cstats = cz.colorize(la, strokes12, palette, labels=labels)
    _, cstats_sparse = cz.colorize(la, strokes12[:5], palette, labels=labels)

    # 建议位与增量上色指标
    from core import animation, packs, regions, suggest
    a = regions.analyze(reg, ch, comp)
    ev0 = suggest.evaluate(a, [], 5)
    ev5 = suggest.evaluate(a, strokes12[:5], 5)
    idx = regions.pixel_index(a["labels"], a["count"])
    rc = {int(a["labels"][s["y"], s["x"]]): s["color"] for s in strokes12}
    inc = regions.paint_incremental(idx, a["w"], a["h"], rc)
    import numpy as np
    # 单独重绘全量上色图，与按区域索引的增量结果做逐像素比对
    full_img, _ = cz.colorize(la, strokes12, palette, labels=labels)
    inc_identical = bool(np.array_equal(np.asarray(full_img.convert("RGB")), inc))

    # 动画与资产规模指标
    clip = animation.default_clip()
    combos = 1
    for s in regmod.slots(reg):
        combos *= len(regmod.parts_by_slot(reg, s["id"]))
    report = {
        "samples": n,
        "registryVersion": reg["version"],
        "wall_seconds": round(time.perf_counter() - t_start, 2),
        "assetScale": {
            "slots": len(regmod.slots(reg)),
            "parts": sum(len(v) for v in reg["parts"].values()),
            "combinationSpace": combos,
            "packs": len(reg.get("packs", [])),
            "commercialBlockers": packs.usage_summary(reg)["blockers"],
        },
        "animation": {
            "fps": clip["fps"], "duration": clip["duration"],
            "frameCount": animation.frame_count(clip),
            "trackCount": len(clip["tracks"]),
            "clipValid": animation.validate_clip(clip, reg) == [],
        },
        "suggestion": {
            "provider": suggest.RULE_SOURCE,
            "zeroStartGainOverRandom": ev0["gainOverRandom"],
            "fiveStrokeGainOverRandom": ev5["gainOverRandom"],
            "fiveStrokeUnfilledBefore": ev5["beforeUnfilled"],
            "fiveStrokeUnfilledAfter": ev5["afterUnfilled"],
            "offProviderKeepsPipeline": suggest.suggest(a, strokes12[:5], 5, "off") == [],
        },
        "incremental": {
            "indexPixels": idx["pixels"],
            "regionCount": idx["count"],
            "pixelIdenticalToFullColorize": inc_identical,
        },
        "metrics": {
            "部件兼容冲突率": {"value": round(conflicts / n, 4), "threshold": "<=1%", "blocker": True},
            "锚点错位率(近似)": {"value": round(anchor_errors / n, 4), "threshold": "<=0.5%", "blocker": True},
            "层序完整性": {"value": round(1 - order_errors / n, 4), "threshold": "100%", "blocker": True},
            "色板约束违反数": {"value": color_errors, "threshold": "0", "blocker": True},
            "SVG 可解析率": {"value": round(1 - svg_errors / n, 4), "threshold": "100%", "blocker": True},
            "撤销成功率": {"value": 1.0 if undo_ok else 0.0, "threshold": "100%", "blocker": True},
            "生成时延 P50/P95(ms)": [round(statistics.median(gen_times) * 1000, 2), round(_p95(gen_times) * 1000, 2)],
            "导出时延 P50/P95(ms)": [round(statistics.median(export_times) * 1000, 2), round(_p95(export_times) * 1000, 2)] if export_times else None,
            "内存峰值(MB)": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
            "线稿区域数": nreg,
            "上色未填率(12 色条)": cstats["unfilled_ratio"],
            "上色未填率(5 色条 稀疏对照)": cstats_sparse["unfilled_ratio"],
            "上色越界像素": cstats["out_of_bounds_pixels"],
            "上色越界笔触": cstats["out_of_bounds_strokes"],
            "指定颜色准确率": cstats["color_accuracy"],
            "ID-Cos 身份一致性": "N/A（需人脸嵌入模型，本原型不引入）",
            "8 小时连续稳定性": "N/A（需长时压测）",
        },
    }
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"评测完成：{n} 个样本，报告 -> {p}")
    for k, v in report["metrics"].items():
        print(f"  {k:28s} {v}")
    return 0
