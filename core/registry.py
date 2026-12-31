"""部件注册表：槽位、层序、兼容规则、色板派生。"""
from __future__ import annotations

import colorsys
import json
from pathlib import Path

DEFAULT_EXPRESSION = {"blink": 0.0, "gazeX": 0.0, "gazeY": 0.0,
                      "smile": 0.5, "browRaise": 0.0, "headTilt": 0.0,
                      "mouthOpen": 0.0}


def load_registry(path: str | Path | None = None) -> dict:
    if path is None:
        path = Path(__file__).resolve().parent.parent / "assets" / "registry.json"
    with open(path, "r", encoding="utf-8") as f:
        reg = json.load(f)
    reg["_path"] = str(path)
    return reg


def slots(reg: dict) -> list[dict]:
    return sorted(reg["slots"], key=lambda s: s["order"])


def parts_by_slot(reg: dict, slot_id: str) -> list[dict]:
    return reg["parts"].get(slot_id, [])


def part_by_id(reg: dict, part_id: str) -> dict | None:
    for ps in reg["parts"].values():
        for p in ps:
            if p["id"] == part_id:
                return p
    return None


def violated_rules(reg: dict, combo: dict) -> list[str]:
    """检查部件组合是否触发兼容规则。combo: {slot: part_id}。"""
    bad = []
    for rule in reg.get("compatibility", []):
        when = rule.get("when", {})
        if any(combo.get(k) != v for k, v in when.items()):
            continue
        for rej in rule.get("reject", []):
            if combo.get(rej["slot"]) == rej["part"]:
                bad.append(rule["id"])
                break
    return bad


def allowed_parts(reg: dict, combo: dict, slot_id: str) -> list[dict]:
    return [p for p in parts_by_slot(reg, slot_id)
            if not violated_rules(reg, {**combo, slot_id: p["id"]})]


def _shade(hex_color: str, factor: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hh, ll, ss = colorsys.rgb_to_hls(r, g, b)
    ll = max(0.0, min(1.0, ll * factor))
    rr, gg, bb = colorsys.hls_to_rgb(hh, ll, ss)
    return "#%02x%02x%02x" % (round(rr * 255), round(gg * 255), round(bb * 255))


def derive_colors(reg: dict, choices: dict | None = None) -> dict:
    """从少量用户可选色派生完整色板（色板约束：所有颜色落在受控色槽内）。"""
    choices = choices or {}
    c = dict(reg["baseColors"])
    for k, opts in reg.get("colorOptions", {}).items():
        c[k] = choices.get(k, opts[0])
    c["skinShade"] = _shade(c["skin"], 0.88)
    c["hairShade"] = _shade(c["hair"], 0.68)
    c["clothShade"] = _shade(c["cloth"], 0.90 if c["cloth"] != "#2d3436" else 1.35)
    return c


def flat_layers(reg: dict, combo: dict, expression: dict | None = None) -> list[dict]:
    """把 (槽位序, 部件内层序) 展平为渲染层序列。

    若图层声明 `mesh`，按 expression 编译成 polygon 图元（网格 deformer），
    使既有渲染 / SVG / 指纹链路无需区分图元来源。
    """
    from . import mesh as meshmod
    out = []
    for s in slots(reg):
        part = part_by_id(reg, combo.get(s["id"], ""))
        if part is None:
            continue
        for i, layer in enumerate(part.get("layers", [])):
            sh = layer.get("shapes", [])
            if layer.get("mesh"):
                sh = meshmod.compile_mesh(layer["mesh"], expression or {})
            out.append({"slot": s["id"], "slotOrder": s["order"], "part": part["id"],
                        "partLabel": part["label"], "layer": layer["name"],
                        "layerIndex": i, "shapes": sh,
                        "license": part.get("license", "unknown")})
    return out
