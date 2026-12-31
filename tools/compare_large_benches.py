#!/usr/bin/env python3
"""把三份 1024px×48 帧编码链路基准合并成格式选型对照。

输入（均由 `node web/verify.js` 用**同一组程序化帧**分别跑出）：
- `eval/large_delta_bench.json`：GIF 帧差分 + 局部色表
- `eval/apng_delta_large_bench.json`：APNG 局部帧
- `eval/global_stream_large_bench.json`：GIF 流式全局色表（中位切割，v0.14 新增）

因此耗时与体积可比；均不含画布真实绘制成本，也不等于浏览器端交互耗时。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "eval"


def load(name: str) -> dict:
    p = EVAL / name
    if not p.exists():
        raise SystemExit(f"缺少 {name}，请先运行 node web/verify.js")
    return json.loads(p.read_text(encoding="utf-8"))


def main():
    gif = load("large_delta_bench.json")
    apng = load("apng_delta_large_bench.json")
    gs = load("global_stream_large_bench.json")
    for name, d in (("GIF 帧差分", gif), ("APNG 局部帧", apng), ("流式全局色表", gs)):
        if d.get("canvas") != 1024 or d.get("frames") != 48:
            raise SystemExit(f"{name} 的画布/帧数口径不一致，不可对照")
    ratio = apng["outputBytes"] / gif["outputBytes"]
    report = {
        "note": "同画布 1024px × 48 帧、同一组程序化帧、同为流式编码链路；"
                "不含画布真实绘制成本，也不等于浏览器端交互耗时。"
                "耗时随机器负载波动，以各份原始 json 的最新一次结果为准。",
        "canvas": 1024, "frames": 48,
        "samples": {
            "gifDelta": {
                "format": "GIF89a 帧差分 + 局部色表",
                "color": "≤256 索引色 + 1 透明索引",
                "ms": gif["totalMs"], "bytes": gif["outputBytes"],
                "maxRectRatio": gif["maxRectRatio"],
            },
            "apngDelta": {
                "format": "APNG 局部帧（fcTL 帧矩形）",
                "color": "真彩 RGBA + 8bit alpha",
                "ms": apng["totalMs"], "bytes": apng["outputBytes"],
                "maxRectRatio": apng["maxRectRatio"],
            },
            "gifGlobalStream": {
                "format": "GIF89a 流式全局色表（中位切割）",
                "color": "≤256 索引色 + 1 透明索引",
                "ms": gs["totalMs"], "bytes": gs["outputBytes"],
                "cacheBytes": gs["cacheBytes"],
                "cacheRatioOfRaw": gs["cacheRatioOfRaw"],
                "finishMs": gs["finishMs"],
            },
        },
        "bytesRatioAPNGoverGIF": round(ratio, 4),
        "byteDifference": apng["outputBytes"] - gif["outputBytes"],
        "msDifference": apng["totalMs"] - gif["totalMs"],
        "globalStreamOverheadVsDelta": {
            "bytes": gs["outputBytes"] - gif["outputBytes"],
            "ms": gs["totalMs"] - gif["totalMs"],
            "note": "全局色表需缓存全部压缩帧并在 finish 时两遍解压，"
                    "与局部帧编码的差距即「精度换内存/时间」的代价",
        },
        "conclusion": "参数化角色动画（大面积不变 + 少量局部变化）下，"
                      "两种局部帧编码的体积与耗时接近；APNG 额外保留真彩与 8bit alpha，"
                      "GIF 的优势在平台兼容性。流式全局色表精度更高但需压缩帧缓存与两遍解压，"
                      "代价已量化。应选 APNG 局部帧作为默认成片格式，"
                      "仅在目标平台不支持 APNG 时回退 GIF 帧差分；"
                      "全局色表留给静态色数敏感、帧数较少的场景。",
        "caveats": [
            "样本为程序化色块，不含真实美术资产的纹理与渐变",
            "不含画布真实绘制成本（真实浏览器端需另行测量）",
            "APNG 逐帧抽取必须按 dispose_op/blend_op 合成；GIF 依赖 disposal=1 + 透明索引",
            "全局色表的 cacheBytes 为压缩帧缓存量，不等于进程峰值 RSS",
        ],
    }
    p = EVAL / "format_bench_comparison.json"
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成 {p}")
    for key in ("gifDelta", "apngDelta", "gifGlobalStream"):
        s = report["samples"][key]
        print(f"  {key}: {s['bytes']:,} B / {s['ms']} ms")
    print(f"  体积比 APNG/GIF 帧差分 {ratio:.4f}，差 {report['byteDifference']:+,} B")
    o = report["globalStreamOverheadVsDelta"]
    print(f"  全局色表相对帧差分：{o['bytes']:+,} B / {o['ms']:+,} ms")


if __name__ == "__main__":
    main()
