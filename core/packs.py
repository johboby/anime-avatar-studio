"""部件包（asset pack）：创作者生态与授权粒度的最小数据模型。

借鉴 Picrew「每个 image maker 的授权范围由创作者自选」，把授权从
「注册表级」下沉到「部件包级」，并让许可 BOM 能表达包粒度。
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from . import shapes

PACK_SCHEMA = "aas.pack/0.1"
USAGE_KEYS = ("personal", "commercial", "derivative", "redistribution")


def usage(personal: bool = True, commercial: bool = False,
          derivative: bool = False, redistribution: bool = False) -> dict:
    return {"personal": bool(personal), "commercial": bool(commercial),
            "derivative": bool(derivative), "redistribution": bool(redistribution)}


def validate_pack(pack: dict, reg: dict | None = None) -> list[str]:
    errs = []
    if pack.get("schema") != PACK_SCHEMA:
        errs.append("pack schema 版本不匹配")
    for k in ("id", "name", "version", "creator", "licenseSpdx"):
        if not pack.get(k):
            errs.append(f"缺少字段: {k}")
    u = pack.get("usage", {})
    for k in USAGE_KEYS:
        if k not in u:
            errs.append(f"usage 缺少: {k}")
        elif not isinstance(u[k], bool):
            errs.append(f"usage.{k} 必须为布尔")
    if u.get("redistribution") and not u.get("commercial"):
        errs.append("redistribution=True 但 commercial=False，商业再分发条款冲突")
    if reg:
        slot_ids = {s["id"] for s in reg["slots"]}
        reg_part_ids = {p["id"] for ps in reg["parts"].values() for p in ps}
        for slot, parts in (pack.get("parts") or {}).items():
            if slot not in slot_ids:
                errs.append(f"未知槽位: {slot}")
            for p in parts:
                if not p.get("id") or not p.get("label"):
                    errs.append(f"{slot} 中存在缺少 id/label 的部件")
                if p.get("id") in reg_part_ids:
                    errs.append(f"部件 id 与基础库冲突: {p['id']}")
                if not p.get("licenseSpdx"):
                    errs.append(f"部件 {p.get('id')} 缺 licenseSpdx")
                for layer in p.get("layers", []):
                    if layer.get("mesh"):
                        from . import mesh as meshmod
                        for e in meshmod.validate_mesh(layer["mesh"], p.get("colorSlots")):
                            errs.append(f"部件 {p.get('id')} 的 mesh: {e}")
                    for shape in layer.get("shapes", []):
                        if shape.get("type") not in ("ellipse", "rect", "polygon", "polyline"):
                            errs.append(f"部件 {p.get('id')} 含未知图元 {shape.get('type')}")
                        for e in shapes.validate_morph_curve(shape):
                            errs.append(f"部件 {p.get('id')} 的 morph.curve: {e}")
        for rule in pack.get("compatibility", []):
            if not rule.get("id") or not rule.get("reason"):
                errs.append("兼容规则缺少 id/reason")
    return errs


def load_pack(path: str | Path) -> dict:
    p = Path(path)
    pack = json.loads(p.read_text(encoding="utf-8"))
    pack["_path"] = str(p)
    return pack


def pack_hash(pack: dict) -> str:
    d = {k: v for k, v in pack.items() if not k.startswith("_")}
    return hashlib.sha256(json.dumps(d, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def merge(reg: dict, packs: list[dict], strict: bool = True) -> dict:
    """把若干部件包合并进注册表，返回新注册表（不改动原对象）。

    - 部件按槽位追加；兼容规则追加（id 去重）
    - colorOptions 可由包扩展候选色
    - 记录 packs 元数据与授权摘要，供 BOM 与 UI 使用
    """
    out = copy.deepcopy(reg)
    out.pop("_path", None)
    out["packs"] = []
    for pack in packs:
        if strict:
            errs = validate_pack(pack, out)
            if errs:
                raise ValueError(f"部件包 {pack.get('id')} 校验失败: {errs}")
        for slot, parts in (pack.get("parts") or {}).items():
            out["parts"].setdefault(slot, [])
            for p in parts:
                q = copy.deepcopy(p)
                q["_pack"] = pack["id"]
                q["_usage"] = pack.get("usage", {})
                out["parts"][slot].append(q)
        existing = {r["id"] for r in out["compatibility"]}
        for r in pack.get("compatibility", []):
            if r["id"] not in existing:
                out["compatibility"].append(copy.deepcopy(r))
                existing.add(r["id"])
        for k, opts in (pack.get("colorOptions") or {}).items():
            cur = out.setdefault("colorOptions", {}).setdefault(k, [])
            out["colorOptions"][k] = list(dict.fromkeys(cur + list(opts)))
        out["packs"].append({
            "id": pack["id"], "name": pack["name"], "version": pack["version"],
            "creator": pack["creator"], "licenseSpdx": pack["licenseSpdx"],
            "usage": pack.get("usage", {}), "hash": pack_hash(pack),
            "partCount": sum(len(v) for v in (pack.get("parts") or {}).values()),
        })
    out["version"] = reg["version"] + "+packs-" + "-".join(
        p["hash"] for p in out["packs"])
    return out


def base_registry(reg: dict) -> dict:
    """剥离已合并的部件包，返回「基础库」参照，用于重复校验与再次合并。"""
    out = copy.deepcopy(reg)
    for slot, parts in out["parts"].items():
        out["parts"][slot] = [p for p in parts if "_pack" not in p]
    out["version"] = reg["version"].split("+packs-")[0]
    out.pop("packs", None)
    return out


def usage_summary(reg: dict) -> dict:
    """汇总当前注册表的授权覆盖，供发布闸门判断。"""
    packs = reg.get("packs", [])
    return {
        "packCount": len(packs),
        "commercialPacks": [p["id"] for p in packs if p["usage"].get("commercial")],
        "nonCommercialPacks": [p["id"] for p in packs if not p["usage"].get("commercial")],
        "derivativePacks": [p["id"] for p in packs if p["usage"].get("derivative")],
        "redistributablePacks": [p["id"] for p in packs if p["usage"].get("redistribution")],
        "blockers": [f"{p['id']}: 未授权商用" for p in packs if not p["usage"].get("commercial")],
    }


def export_pack_bom(reg: dict, outdir: str | Path) -> str:
    """按部件包粒度导出授权摘要 CSV（比部件级 BOM 更适合创作者生态）。"""
    import csv
    from datetime import date
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    p = outdir / "packs_license_bom.csv"
    fields = ["条目ID", "名称", "版本", "来源URL", "代码许可SPDX", "权重许可", "数据许可",
              "许可文本本地留存路径与取得日期", "是否含再分发限制", "是否含copyleft及链路位置",
              "是否要求署名及署名文案", "商用是否允许", "是否需签约及合同编号",
              "训练数据来源与授权凭证", "生成的派生资产许可归属", "审查人", "审查日期", "复核周期"]
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fields)
        wr.writeheader()
        for pk in reg.get("packs", []):
            u = pk["usage"]
            wr.writerow({
                "条目ID": pk["id"].upper(), "名称": pk["name"],
                "版本": f'{pk["version"]}#{pk["hash"]}',
                "来源URL": f'assets/packs/{pk["id"]}.json',
                "代码许可SPDX": pk["licenseSpdx"],
                "权重许可": "不适用（无神经网络权重）",
                "数据许可": f'原创图元，{pk["partCount"]} 个部件；创作者 {pk["creator"]}',
                "许可文本本地留存路径与取得日期": f'compliance/snapshots/；{date.today()}',
                "是否含再分发限制": "否" if u.get("redistribution") else "是",
                "是否含copyleft及链路位置": "否",
                "是否要求署名及署名文案": "是：需标注创作者 " + pk["creator"],
                "商用是否允许": "是" if u.get("commercial") else "否",
                "是否需签约及合同编号": "否" if u.get("commercial") else "需取得创作者书面授权",
                "训练数据来源与授权凭证": "不适用",
                "生成的派生资产许可归属": "可加工" if u.get("derivative") else "禁止改作",
                "审查人": "自动生成", "审查日期": str(date.today()), "复核周期": "季度",
            })
    return str(p)
