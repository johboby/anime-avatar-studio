#!/usr/bin/env python3
"""程序化生成部件包（asset packs）与合并后的扩展注册表。

所有图元由参数化模板规则生成，不依赖手绘素材、不使用任何模型，
用于演示「资产供给」可以靠规则 + 参数化变体部分缓解（对应报告扩展点 1）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import packs, registry as regmod  # noqa: E402

LINE = "$line"


def shape(t, **kw):
    return {"type": t, **kw}


def ellipse(b, fill=None, stroke=LINE, sw=3, op=1.0, morph=None, chained=None):
    d = shape("ellipse", bbox=b, stroke=stroke, stroke_width=sw, opacity=op)
    if fill: d["fill"] = fill
    if morph: d["morph"] = morph
    if chained: d["chained"] = chained
    return d


def rect(b, fill=None, stroke=LINE, sw=2, op=1.0, morph=None, chained=None):
    d = shape("rect", bbox=b, stroke=stroke, stroke_width=sw, opacity=op)
    if fill: d["fill"] = fill
    if morph: d["morph"] = morph
    if chained: d["chained"] = chained
    return d


def poly(points, fill=None, stroke=LINE, sw=3, op=1.0, morph=None, chained=None):
    d = shape("polygon", points=points, stroke=stroke, stroke_width=sw, opacity=op)
    if fill: d["fill"] = fill
    if morph: d["morph"] = morph
    if chained: d["chained"] = chained
    return d


def line(points, stroke=LINE, sw=4, morph=None, chained=None):
    d = shape("polyline", points=points, stroke=stroke, stroke_width=sw)
    if morph: d["morph"] = morph
    if chained: d["chained"] = chained
    return d


BLINK_L = {"param": "blink", "kind": "scale", "sx": [1, 1], "sy": [1, 0.1], "anchor": [216, 274]}
BLINK_R = {"param": "blink", "kind": "scale", "sx": [1, 1], "sy": [1, 0.1], "anchor": [296, 274]}
GAZE = ["gaze"]


# ---------------- 眼睛工作室 ----------------
def eye_variant(idx: int, iris_scale: float, upper: float, tilt: float,
                highlight: int, lash: bool) -> dict:
    """参数化眼模板：虹膜大小、上眼睑高度、眼角上挑、高光数、睫毛。"""
    ly = 274 - upper
    ty = 250 - upper
    by = 298 + upper * 0.4
    lx, rx = 190 + tilt, 242 - tilt
    lx2, rx2 = 270 + tilt, 322 - tilt
    iw = 30 * iris_scale
    sh = [ellipse([lx, ty, rx, by], "$white", morph=BLINK_L),
          ellipse([lx2, ty, rx2, by], "$white", morph=BLINK_R)]
    for cx in (216, 296):
        sh.append(ellipse([cx - iw / 2, 256 - iw * 0.6, cx + iw / 2, 292 + iw * 0.2],
                          "$iris", stroke="none", sw=1, morph=BLINK_L if cx < 256 else BLINK_R,
                          chained=GAZE))
        if highlight >= 1:
            sh.append(ellipse([cx - 7, 259, cx + 1, 269], "$highlight", stroke="none", sw=1,
                              morph=BLINK_L if cx < 256 else BLINK_R, chained=GAZE))
        if highlight >= 2:
            sh.append(ellipse([cx + 3, 280, cx + 8, 286], "$highlight", stroke="none", sw=1,
                              op=0.8, morph=BLINK_L if cx < 256 else BLINK_R, chained=GAZE))
    sh.append(line([[lx - 2, ty + 4], [lx + 10, ty - 8], [rx - 10, ty - 8], [rx + 2, ty + 4]],
                   sw=6, morph=BLINK_L))
    sh.append(line([[lx2 - 2, ty + 4], [lx2 + 10, ty - 8], [rx2 - 10, ty - 8], [rx2 + 2, ty + 4]],
                   sw=6, morph=BLINK_R))
    if lash:
        sh += [line([[lx - 2, ty + 4], [lx - 8, ty - 2]], sw=5),
               line([[rx2 + 2, ty + 4], [rx2 + 8, ty - 2]], sw=5)]
    names = ["星瞳", "垂眸", "猫眼", "圆瞳", "锐眸", "半眠"]
    return {"id": f"ey_lab{idx}", "label": f"{names[idx % len(names)]}·变体{idx}",
            "licenseSpdx": "CC-BY-4.0", "license": "CC-BY-4.0",
            "colorSlots": ["iris", "line", "white", "highlight"],
            "layers": [{"name": "eye", "shapes": sh}]}


def brow_variant(idx: int, arch: float, thick: int) -> dict:
    return {"id": f"br_lab{idx}", "label": f"眉型变体{idx}",
            "licenseSpdx": "CC-BY-4.0", "license": "CC-BY-4.0", "colorSlots": [],
            "layers": [{"name": "brow", "shapes": [
                line([[196, 242], [214, 238 - arch], [234, 238 - arch * 0.6]], sw=thick,
                     morph={"param": "browRaise", "kind": "translate", "dx": 0, "dy": -10}),
                line([[278, 238 - arch * 0.6], [298, 238 - arch], [316, 242]], sw=thick,
                     morph={"param": "browRaise", "kind": "translate", "dx": 0, "dy": -10}),
            ]}]}


def mouth_variant(idx: int, width: float, curve: float) -> dict:
    pts = [[256 - width, 334], [256 - width / 2, 334 + curve],
           [256 + width / 2, 334 + curve], [256 + width, 334]]
    return {"id": f"mo_lab{idx}", "label": f"嘴型变体{idx}",
            "licenseSpdx": "CC-BY-4.0", "license": "CC-BY-4.0", "colorSlots": [],
            "layers": [{"name": "mouth", "shapes": [
                line(pts, sw=3, morph={"param": "smile", "kind": "scale",
                                       "sx": [1, 1], "sy": [0.6, 1.5], "anchor": [256, 336]}),
            ]}]}


# ---------------- 发型实验室 ----------------
def bang_variant(idx: int, part: float, strands: int, side_len: int, ahoge: bool) -> dict:
    """参数化刘海：分缝位置、发束数、鬓发长度、呆毛。"""
    base = [[176, 196], [186, 150], [256, 124], [326, 150], [336, 196]]
    tips = []
    for i in range(strands):
        x = 190 + (132 * i) / max(1, strands - 1)
        y = 212 + (part - 0.5) * 40 * (1 if x < 256 else -1) + (i % 2) * 18
        tips.append([round(x), round(y)])
    outline = base + list(reversed(tips))
    sh = [poly(outline, "$hair", sw=3),
          poly([base[0], base[1], [256, 124], [256, 210]] + tips[:max(1, strands // 2)],
               "$hairShade", stroke="none", sw=1, op=0.28)]
    if side_len:
        sh += [poly([[176, 190], [190, 190 + side_len], [202, 190 + side_len], [196, 190]], "$hair", sw=2),
               poly([[316, 190], [310, 190 + side_len], [322, 190 + side_len], [336, 190]], "$hair", sw=2)]
    if ahoge:
        sh.append(line([[256, 126], [258, 92], [284 + idx * 3, 78], [292, 96]], sw=6))
    return {"id": f"fh_lab{idx}", "label": f"刘海变体{idx}" + ("·呆毛" if ahoge else ""),
            "licenseSpdx": "CC0-1.0", "license": "CC0-1.0",
            "colorSlots": ["hair", "hairShade"],
            "layers": [{"name": "bangs", "shapes": sh}]}


def backhair_variant(idx: int, length: int, width: float, twin: bool) -> dict:
    sh = [ellipse([256 - 96 * width, 140, 256 + 96 * width, 140 + length], "$hair", sw=3)]
    if twin:
        sh += [ellipse([116, 186, 186, 452], "$hair", sw=3),
               ellipse([326, 186, 396, 452], "$hair", sw=3),
               rect([126, 190, 176, 214], "$accent", sw=2),
               rect([336, 190, 386, 214], "$accent", sw=2)]
    else:
        sh.append(poly([[256 - 96 * width, 300], [256 - 76 * width, 140 + length],
                        [256 - 50 * width, 140 + length], [256 - 70 * width, 300]],
                       "$hairShade", stroke="none", sw=1, op=0.5))
    return {"id": f"bh_lab{idx}", "label": f"后发变体{idx}" + ("·双马尾" if twin else ""),
            "licenseSpdx": "CC0-1.0", "license": "CC0-1.0",
            "colorSlots": ["hair", "hairShade", "accent"],
            "layers": [{"name": "mass", "shapes": sh}]}


def accessory_variant(idx: int, kind: str) -> dict:
    if kind == "pin":
        sh = [poly([[312, 156], [336, 162], [324, 180], [300, 174]], "$accent", sw=2),
              poly([[320, 170], [342, 188], [332, 196], [312, 178]], "$accent", sw=2)]
    elif kind == "clip":
        sh = [rect([306, 158, 350, 174], "$accent", sw=2),
              line([[312, 166], [344, 166]], sw=3)]
    else:
        sh = [ellipse([300, 150, 340, 190], "$accent", sw=2),
              line([[320, 150], [320, 122]], "$accent", sw=4)]
    return {"id": f"ac_lab{idx}", "label": f"发饰变体{idx}",
            "licenseSpdx": "CC0-1.0", "license": "CC0-1.0",
            "colorSlots": ["accent"], "layers": [{"name": "acc", "shapes": sh}]}


# ---------------- 服装工坊 ----------------
def outfit_variant(idx: int, collar: str, stripe: bool, sleeves: bool, accent_bar: bool) -> dict:
    sh = [rect([238, 348, 274, 406], "$skin", sw=2),
          poly([[146, 512], [146, 458], [196, 410], [238, 396], [274, 396],
                [316, 410], [366, 458], [366, 512]], "$cloth", sw=3)]
    if collar == "sailor":
        sh += [poly([[196, 410], [238, 396], [256, 442], [274, 396], [316, 410], [256, 462]],
                    "$clothShade", sw=2),
               poly([[232, 402], [280, 402], [270, 452], [242, 452]], "$accent", sw=2)]
    elif collar == "v":
        sh += [poly([[226, 400], [256, 456], [286, 400]], "$clothShade", sw=2),
               line([[238, 402], [256, 440], [274, 402]], "$accent", sw=4)]
    else:
        sh += [ellipse([206, 392, 306, 440], "$clothShade", sw=2),
               poly([[226, 402], [286, 402], [256, 448]], "$cloth", sw=2)]
    if sleeves:
        sh += [poly([[146, 458], [176, 466], [184, 512], [146, 512]], "$clothShade", sw=2),
               poly([[366, 458], [336, 466], [328, 512], [366, 512]], "$clothShade", sw=2)]
    if stripe:
        for y in (470, 486, 502):
            sh.append(line([[152, y], [360, y]], "$accent", sw=3))
    if accent_bar:
        sh.append(rect([150, 462, 362, 478], "$accent", sw=2))
    return {"id": f"of_lab{idx}", "label": f"服装变体{idx}·{ {'sailor':'水手领','v':'V领','round':'圆领'}[collar] }",
            "licenseSpdx": "CC-BY-NC-4.0", "license": "CC-BY-NC-4.0",
            "colorSlots": ["skin", "cloth", "clothShade", "accent"],
            "layers": [{"name": "body", "shapes": sh}]}


def build_packs() -> list[dict]:
    eyes = [eye_variant(i, 0.75 + 0.12 * (i % 4), 4 + 3 * (i % 3), (i % 3 - 1) * 4,
                        1 + i % 2, bool(i % 2)) for i in range(6)]
    brows = [brow_variant(i, 4 + 4 * i, 4 + i) for i in range(3)]
    mouths = [mouth_variant(i, 12 + 4 * i, 6 + 3 * (i % 3)) for i in range(4)]
    p1 = {"schema": packs.PACK_SCHEMA, "id": "pack_eye_studio", "name": "眼眸工作室",
          "version": "1.0.0", "creator": "AAS 程序化生成器", "licenseSpdx": "CC-BY-4.0",
          "usage": packs.usage(True, True, True, True),
          "description": "由参数化模板生成的眼部部件，需署名，可改作与再分发",
          "colorOptions": {"iris": ["#ff9ff3", "#54a0ff", "#1dd1a1"]},
          "parts": {"eyes": eyes, "brows": brows, "mouth": mouths}, "compatibility": []}

    bangs = [bang_variant(i, 0.3 + 0.1 * (i % 4), 4 + i % 3, 96 + 20 * (i % 3), i == 5) for i in range(6)]
    backs = [backhair_variant(i, 210 + 30 * (i % 3), 0.9 + 0.08 * (i % 3), i in (2, 5)) for i in range(6)]
    accs = [accessory_variant(i, k) for i, k in enumerate(("pin", "clip", "bow", "star", "pin"))]
    p2 = {"schema": packs.PACK_SCHEMA, "id": "pack_hair_lab", "name": "发型实验室",
          "version": "1.0.0", "creator": "AAS 程序化生成器", "licenseSpdx": "CC0-1.0",
          "usage": packs.usage(True, True, True, True),
          "description": "参数化发束、分缝与呆毛生成的发型部件，CC0 无需署名",
          "colorOptions": {"hair": ["#00b894", "#e84118", "#fbc531"]},
          "parts": {"front_hair": bangs, "back_hair": backs, "accessory": accs},
          "compatibility": [
              {"id": "P2-R1", "when": {"front_hair": "fh_lab5"},
               "reject": [{"slot": "accessory", "part": "ac_lab0"}],
               "reason": "呆毛变体与发夹变体占位冲突"},
          ]}

    outfits = [outfit_variant(i, ("sailor", "v", "round")[i % 3], bool(i % 2),
                              bool(i % 3), i in (1, 4)) for i in range(6)]
    p3 = {"schema": packs.PACK_SCHEMA, "id": "pack_outfit_atelier", "name": "服装工坊（非商用示例）",
          "version": "0.9.0", "creator": "示例创作者", "licenseSpdx": "CC-BY-NC-4.0",
          "usage": packs.usage(True, False, False, False),
          "description": "演示授权闸门：仅个人使用、禁止商用与改作，导出时列为 blocker",
          "colorOptions": {}, "parts": {"outfit": outfits}, "compatibility": []}
    return [p1, p2, p3]


def main():
    packs_dir = ROOT / "assets" / "packs"
    packs_dir.mkdir(parents=True, exist_ok=True)
    ps = build_packs()
    reg = regmod.load_registry()
    loaded = []
    for pk in ps:
        p = packs_dir / f'{pk["id"]}.json'
        p.write_text(json.dumps(pk, ensure_ascii=False, indent=2), encoding="utf-8")
        loaded.append(packs.load_pack(p))
        errs = packs.validate_pack(loaded[-1], reg)
        print(f'  包 {pk["id"]}: {sum(len(v) for v in pk["parts"].values())} 个部件，校验 {errs or "PASS"}')
    ext = packs.merge(reg, loaded)
    out = ROOT / "assets" / "registry_extended.json"
    out.write_text(json.dumps(ext, ensure_ascii=False, indent=2), encoding="utf-8")
    total = sum(len(v) for v in ext["parts"].values())
    combos = 1
    for s in ext["slots"]:
        combos *= len(ext["parts"][s["id"]])
    print(f"已生成 {out}：{total} 个部件 / {len(ext['packs'])} 个包 / 组合空间 {combos:,}")
    print("授权摘要:", json.dumps(packs.usage_summary(ext), ensure_ascii=False))


if __name__ == "__main__":
    main()
