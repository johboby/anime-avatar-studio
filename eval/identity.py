"""身份一致性可测基线：把「ID-Cos = N/A」降级为可进 CI 的结构/感知哈希指标。

**不是** CLIP / ArcFace 之类的人脸嵌入余弦相似度（那需要模型，与硬约束冲突）；
而是对「同一角色在不同导出/尺寸/动画帧下是否仍是同一角色」做确定性度量：
参数快照、SVG 结构哈希、dHash 感知哈希、跨角色区分度、动画帧身份保持度。
"""
from __future__ import annotations

import hashlib
import json
import statistics
from pathlib import Path

import numpy as np
from PIL import Image

from core import animation, character, registry as regmod, render_png, render_svg

ROOT = Path(__file__).resolve().parent.parent


def dhash(img: Image.Image, size: int = 8) -> int:
    """差分感知哈希：缩到 (size+1)×size 灰度，比较水平相邻像素，得 size² 位整数。"""
    a = np.asarray(img.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS),
                   dtype=np.int16)
    bits = (a[:, 1:] > a[:, :-1]).ravel()
    out = 0
    for b in bits:
        out = (out << 1) | int(b)
    return out


def ham(a: int, b: int, size: int = 8) -> int:
    return (a ^ b).bit_count()


def sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def char_image(reg: dict, ch: dict) -> Image.Image:
    return render_png.composite(render_png.render_layers(reg, ch)).convert("RGB")


def run(out: str = "eval/identity.json", registry: str | None = None,
        roles: int = 24, seed0: int = 4000) -> dict:
    reg = regmod.load_registry(registry)
    chars = [character.generate(reg, seed0 + i) for i in range(roles)]

    # 1) 参数快照可复现性：同 seed 重复生成，快照应完全一致
    repeat = [character.generate(reg, seed0) for _ in range(5)]
    snap_set = {c["parameterSnapshot"] for c in repeat}
    snap_repro = len(snap_set) == 1

    # 2) SVG 结构身份：同角色重复导出同哈希；跨角色全部不同
    svg_hashes = [sha(render_svg.render_svg(reg, c)) for c in chars]
    svg_repeat = sha(render_svg.render_svg(reg, chars[0])) == svg_hashes[0]
    svg_unique = len(set(svg_hashes))

    # 3) 感知哈希自相似：PNG 编解码 + 尺寸缩放 round-trip
    img0 = char_image(reg, chars[0])
    h0 = dhash(img0)
    self_dists = []
    import io
    for scale in (0.5, 0.75, 1.0):
        n = max(16, int(512 * scale))
        tmp = img0.resize((n, n), Image.Resampling.LANCZOS)
        buf = io.BytesIO(); tmp.save(buf, format="PNG")
        rt = Image.open(io.BytesIO(buf.getvalue())).resize((512, 512),
                                                           Image.Resampling.LANCZOS)
        self_dists.append(ham(h0, dhash(rt)))

    # 4) 跨角色区分度：两两 dHash 距离 + 结构指纹诊断
    hashes = [dhash(char_image(reg, c)) for c in chars]
    gids = [sha("|".join(f"{m['slotOrder']:02d}_{m['slot']}_{m['part']}_{m['layer']}"
                          for m in regmod.flat_layers(reg, c["parts"], c["expression"])))
            for c in chars]
    cross = [ham(hashes[i], hashes[j]) for i in range(roles) for j in range(i + 1, roles)]
    near = [(i, j) for i in range(roles) for j in range(i + 1, roles)
            if ham(hashes[i], hashes[j]) <= 2]
    near_same_structure = sum(1 for i, j in near if gids[i] == gids[j])

    # 5) 动画帧身份保持度：待机循环 48 帧内表情变化不应改变身份
    clip = animation.default_clip()
    frame_hashes = []
    for i in range(animation.frame_count(clip)):
        expr = animation.sample(clip, i / clip["fps"], chars[0]["expression"])
        c = {**chars[0], "expression": expr}
        frame_hashes.append(dhash(char_image(reg, c)))
    frame_max = max(ham(frame_hashes[0], h) for h in frame_hashes)

    metrics = {
        "参数快照可复现": snap_repro,
        "SVG重复导出同哈希": svg_repeat,
        "SVG跨角色唯一数": svg_unique,
        "跨角色期望唯一数": roles,
        "感知哈希自相似最大汉明距离": max(self_dists),
        "感知哈希自相似各档": self_dists,
        "跨角色汉明距离均值": round(statistics.mean(cross), 2),
        "跨角色汉明距离最小": min(cross),
        "跨角色对数": len(cross),
        "近重复角色对数": len(near),
        "近重复对数中结构指纹相同": near_same_structure,
        "结构指纹唯一数": len(set(gids)),
        "动画帧身份最大偏移": frame_max,
        "动画帧数": len(frame_hashes),
    }
    # 判定：自相似高、跨角色均值显著高、表情变化远小于换角色；
    # min(cross) 不设阈值——dHash 对「仅配色不同」的角色天然无法区分，已在指标中显式披露
    ok = (snap_repro and svg_repeat and svg_unique == roles
          and max(self_dists) <= 2
          and statistics.mean(cross) >= 5
          and frame_max < statistics.mean(cross)
          and len(set(gids)) == roles)
    report = {
        "schema": "aas.identity/0.1", "registryVersion": reg["version"],
        "roles": roles, "hash": "dHash-8x8 (64bit)",
        "metrics": metrics, "pass": ok,
        "note": "结构与感知哈希一致性，非人脸嵌入 ID-Cos；不含模型推理。"
                "dHash 对仅配色/小部件差异的角色区分度有限，故显式披露近重复对与结构指纹唯一数；"
                "跨角色距离以本资产库角色为样本，不代表真实人脸区分度。",
    }
    p = ROOT / out if not Path(out).is_absolute() else Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    import sys
    r = run(roles=int(sys.argv[1]) if len(sys.argv) > 1 else 24)
    print(json.dumps(r["metrics"], ensure_ascii=False, indent=2))
    print("PASS" if r["pass"] else "FAIL")
