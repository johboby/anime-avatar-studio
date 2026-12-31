"""连续稳定性压测：把「8 小时稳定性 N/A」降级为可复现的短时基线。

循环执行典型工作流（生成 → 校验 → 光栅渲染 → SVG 导出 → 规则上色 → 快照），
统计错误率、逐轮耗时分布与常驻内存增长，输出 eval/stability.json。
这不是 8 小时长时压测，只是可进 CI 的回归基线。
"""
from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

import numpy as np

from core import character, colorize as cz, regions, registry as regmod
from core import render_png, render_svg

ROOT = Path(__file__).resolve().parent.parent


def current_rss_mb() -> float:
    """Linux /proc 常驻内存；不可用时回退到 ru_maxrss（只增不减，仅作参考）。"""
    try:
        with open("/proc/self/statm") as f:
            pages = int(f.read().split()[1])
        return pages * 4096 / 1024 / 1024
    except Exception:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def one_round(reg: dict, seed: int) -> dict:
    ch = character.generate(reg, seed)
    errs = character.validate(reg, ch)
    layers = render_png.render_layers(reg, ch)
    comp = render_png.composite(layers)
    svg = render_svg.render_svg(reg, ch)
    a = regions.analyze(reg, ch, comp)
    strokes = regions.auto_strokes(a, 5)
    _, stats = cz.colorize(a["lineart"], strokes, a["palette"], labels=a["labels"])
    if not ch.get("parameterSnapshot"):
        raise ValueError("角色缺少参数快照")
    return {
        "layers": len(layers), "svgBytes": len(svg),
        "regions": a["count"], "unfilled": stats["unfilled_ratio"],
        "oob": stats["out_of_bounds_pixels"],
        "rejected": len(stats["rejected_strokes"]),
        "errors": errs,
    }


def run(rounds: int = 200, out: str = "eval/stability.json",
        registry: str = "assets/registry.json", seed0: int = 1000,
        warmup: int = 10, trace: bool = False) -> dict:
    # registry 为 None 时用默认资产库；相对路径按项目根解析
    if registry and not Path(registry).is_absolute():
        registry = str(ROOT / registry)
    reg = regmod.load_registry(registry)
    if trace:
        import tracemalloc
        tracemalloc.start()
    rss_cold = current_rss_mb()
    # 预热：让 numpy/PIL 的惰性加载与分配器缓存稳定，避免把冷启动误判为内存泄漏
    for i in range(warmup):
        one_round(reg, seed0 - warmup + i)
    rss0 = current_rss_mb()
    py0 = (tracemalloc.get_traced_memory()[0] / 1024 / 1024) if trace else None
    times, errors, oob, rejected, unfilled = [], [], 0, 0, []
    exceptions = []
    rss_trace = [(0, rss0, py0)]
    sample_every = max(1, rounds // 10)
    t_start = time.perf_counter()
    for i in range(rounds):
        t0 = time.perf_counter()
        try:
            r = one_round(reg, seed0 + i)
            times.append(time.perf_counter() - t0)
            errors.extend(r["errors"])
            oob += r["oob"]
            rejected += r["rejected"]
            unfilled.append(r["unfilled"])
        except Exception as e:  # 单轮异常不中断整体压测，但必须记录
            exceptions.append(f"round {i}: {type(e).__name__}: {e}")
        if (i + 1) % sample_every == 0:
            py = (tracemalloc.get_traced_memory()[0] / 1024 / 1024) if trace else None
            rss_trace.append((i + 1, current_rss_mb(), py))
    wall = time.perf_counter() - t_start
    rss1 = current_rss_mb()
    srt = sorted(times)
    p95 = srt[min(len(srt) - 1, int(len(srt) * 0.95))] if srt else 0
    # 分段 RSS 的最小二乘斜率 + 按单轮 P50 折算的 8 小时外推（仅推断，非实测）
    def slope_of(field):
        """返回 (斜率, R², 斜率标准误)。短窗口内 RSS 波动常远大于真实泄漏，
        用 R² 与标准误判定外推是否可信，避免把采样噪声线性放大成 GB 级结论。"""
        pts = [(p[0], p[field]) for p in rss_trace if p[field] is not None]
        if len(pts) < 3:
            return 0.0, 0.0, None
        n = len(pts)
        mx = sum(p[0] for p in pts) / n
        my = sum(p[1] for p in pts) / n
        den = sum((p[0] - mx) ** 2 for p in pts)
        b = (sum((p[0] - mx) * (p[1] - my) for p in pts) / den) if den else 0.0
        a = my - b * mx
        ssr = sum((p[1] - (a + b * p[0])) ** 2 for p in pts)
        sst = sum((p[1] - my) ** 2 for p in pts)
        r2 = 1 - ssr / sst if sst > 0 else 0.0
        se = (ssr / (n - 2)) ** 0.5 / (den ** 0.5) if den > 0 and ssr > 0 else 0.0
        return b, r2, se
    slope, rss_r2, rss_se = slope_of(1)
    py_slope, py_r2, py_se = slope_of(2) if trace else (None, None, None)
    # 低 R² 或斜率不显著 → 明确判定「不建议外推」，不再给一个看似精确的 GB 级数字
    significant = rss_r2 >= 0.5 and rss_se is not None and abs(slope) > 2 * rss_se
    confidence = "可参考（RSS 呈显著线性趋势）" if significant \
        else "低置信（RSS 波动主导，线性外推不可用）"
    py_peak = (tracemalloc.get_traced_memory()[1] / 1024 / 1024) if trace else None
    p50 = statistics.median(times) if times else 1.0
    rounds_8h = 8 * 3600 / p50
    extrapolated = slope * rounds_8h
    report = {
        "rounds": rounds, "registryVersion": reg["version"],
        "wallSeconds": round(wall, 2),
        "workflow": "generate→validate→render→svg→analyze→colorize→snapshot",
        "metrics": {
            "异常轮数": len(exceptions),
            "契约校验错误数": len(errors),
            "上色越界像素": oob,
            "被拒笔触数": rejected,
            "单轮时延P50(ms)": round(statistics.median(times) * 1000, 2) if times else None,
            "单轮时延P95(ms)": round(p95 * 1000, 2),
            "单轮时延最大(ms)": round(max(times) * 1000, 2) if times else None,
            "冷启动RSS(MB)": round(rss_cold, 1),
            "预热后起止RSS(MB)": [round(rss0, 1), round(rss1, 1)],
            "预热后RSS增长(MB)": round(rss1 - rss0, 1),
            "预热轮数": warmup,
            "RSS采样点": [dict([("轮", p[0]), ("MB", round(p[1], 2))]
                              + ([("Python堆MB", round(p[2], 2))] if p[2] is not None else []))
                         for p in rss_trace],
            "RSS斜率(MB/轮)": round(slope, 6),
            "RSS斜率R2": round(rss_r2, 4),
            "RSS斜率标准误(MB/轮)": round(rss_se, 6) if rss_se is not None else None,
            "外推置信度": confidence,
            "8小时外推轮数": round(rounds_8h),
            "8小时外推RSS增长(MB)": round(extrapolated, 2) if significant else None,
            "tracemalloc归因": trace,
            **({"Python堆峰值(MB)": round(py_peak, 2),
                "Python堆斜率(MB/轮)": round(py_slope, 6),
                "Python堆斜率R2": round(py_r2, 4),
                "8小时外推Python堆增长(MB)": round(py_slope * rounds_8h, 2)} if trace else {}),
            "未填率均值": round(statistics.mean(unfilled), 4) if unfilled else None,
        },
        "exceptions": exceptions[:10],
        "errors": errors[:10],
        "note": "短时连续压测基线，非 8 小时长时稳定性测试。8 小时数值为分段斜率外推的推断值，"
                "且仅当 R²≥0.5 且 |斜率|>2×标准误时给出，否则外推置信度判为低置信并置空。"
                "开启 tracemalloc 后可区分 Python 对象堆与分配器/原生库 RSS 的贡献，仅作回归参考",
    }
    p = ROOT / out if not Path(out).is_absolute() else Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    ok = not exceptions and not errors and oob == 0 and rejected == 0
    report["pass"] = ok
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    import sys
    r = run(int(sys.argv[1]) if len(sys.argv) > 1 else 200)
    print(json.dumps(r["metrics"], ensure_ascii=False, indent=2))
    print("PASS" if r["pass"] else "FAIL")
