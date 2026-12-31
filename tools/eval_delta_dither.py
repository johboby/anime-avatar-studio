#!/usr/bin/env python3
"""GIF 帧差分 + 局部色表误差扩散评测。

样本与 `web/verify.js` 的 gif_delta_dither 用例同公式（确定性）：
128px×12 帧，背景纯色，每帧一个 20×40 的渐变差异块水平移动。
评测回答两个问题：
1. 抖动是否改善「区域平均色偏」（4×4 块均值误差）？
2. 代价是什么（逐像素误差、体积、LZW 压缩率）？
并加一条公式一致性闸门：Python 重建的第 0 帧与 base GIF 首帧误差
必须落在中位切割量化误差范围内，防止两侧样本漂移后给出无意义结论。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageSequence

ROOT = Path(__file__).resolve().parent.parent
N, CNT, BS = 128, 12, 4


def frames() -> np.ndarray:
    out = np.zeros((CNT, N, N, 3), dtype=np.int16)
    out[..., 0], out[..., 1], out[..., 2] = 220, 225, 235
    for f in range(CNT):
        cx = 20 + f * 3
        for y in range(40, 80):
            for x in range(cx, cx + 20):
                out[f, y, x] = (30 + (x - cx) * 10 + f * 3,
                                60 + (y - 40) * 4,
                                180 - (x - cx) * 6)
    return out


def decoded(path: Path) -> np.ndarray:
    im = Image.open(path)
    return np.array([f.convert("RGB") for f in ImageSequence.Iterator(im)], dtype=np.int16)


def errors(src: np.ndarray, got: np.ndarray) -> dict:
    d = np.abs(src - got)
    pixel = float(d.mean())
    # 4×4 块的平均色误差：衡量感知上的区域色偏
    bm = []
    for f in range(src.shape[0]):
        for by in range(0, N, BS):
            for bx in range(0, N, BS):
                a = src[f, by:by + BS, bx:bx + BS].mean(axis=(0, 1))
                b = got[f, by:by + BS, bx:bx + BS].mean(axis=(0, 1))
                bm.append(np.abs(a - b).mean())
    return {"pixelError": round(pixel, 4), "blockMeanError": round(float(np.mean(bm)), 4)}


def main():
    base_p = ROOT / "eval" / "gif_delta_base_verify.gif"
    dith_p = ROOT / "eval" / "gif_delta_dither_verify.gif"
    if not (base_p.exists() and dith_p.exists()):
        raise SystemExit("请先运行 node web/verify.js 生成两份 GIF 样本")
    src = frames()
    base, dith = decoded(base_p), decoded(dith_p)
    if base.shape != src.shape or dith.shape != src.shape:
        raise SystemExit("解码帧数与样本不一致")
    # 公式一致性闸门：首帧用中位切割局部色表，误差应远小于未量化的随机偏差
    gate = float(np.abs(src[0] - base[0]).mean())
    if gate > 20:
        raise SystemExit(f"Python/JS 样本公式疑似漂移：首帧误差 {gate:.3f}")
    eb, ed = errors(src, base), errors(src, dith)
    diff_px = int((base != dith).any(axis=3).sum())
    report = {
        "note": "帧差分模式下只在变化矩形内的变化像素做 Floyd–Steinberg；"
                "局部色表项数、变化矩形与透明索引语义均不变。"
                "首帧仍为中位切割非抖动基线。",
        "canvas": N, "frames": CNT, "blockSize": BS,
        "formulaGateFirstFrameError": round(gate, 4),
        "base": {"bytes": base_p.stat().st_size, **eb},
        "dither": {"bytes": dith_p.stat().st_size, **ed},
        "changedPixels": diff_px,
        "blockErrorChange": round(ed["blockMeanError"] - eb["blockMeanError"], 4),
        "pixelErrorChange": round(ed["pixelError"] - eb["pixelError"], 4),
        "bytesChange": dith_p.stat().st_size - base_p.stat().st_size,
        "conclusion": "见 blockErrorChange / pixelErrorChange / bytesChange；"
                      "不得只按体积或单一误差断言优劣",
    }
    p = ROOT / "eval" / "gif_delta_dither_eval.json"
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成 {p}")
    print(f"  块均值误差 {eb['blockMeanError']} → {ed['blockMeanError']} "
          f"({report['blockErrorChange']:+.4f})")
    print(f"  逐像素误差 {eb['pixelError']} → {ed['pixelError']} "
          f"({report['pixelErrorChange']:+.4f})")
    print(f"  体积 {report['base']['bytes']} → {report['dither']['bytes']} B "
          f"({report['bytesChange']:+d})，变化像素 {diff_px}")


if __name__ == "__main__":
    main()
