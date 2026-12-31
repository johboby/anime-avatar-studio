"""导出层：PNG / 分层 SVG / 分层 PNG + 清单 / 角色 JSON / 线稿 / 兼容层序描述。"""
from __future__ import annotations

import csv
import hashlib
import json
from datetime import date
from pathlib import Path

from . import colorize as cz
from . import registry as regmod
from . import render_png, render_svg

ALL_FORMATS = ["png", "svg", "json", "layers", "lineart", "descriptors", "bom"]

BOM_FIELDS = ["条目ID", "名称", "版本", "来源URL", "代码许可SPDX", "权重许可", "数据许可",
              "许可文本本地留存路径与取得日期", "是否含再分发限制", "是否含copyleft及链路位置",
              "是否要求署名及署名文案", "商用是否允许", "是否需签约及合同编号",
              "训练数据来源与授权凭证", "生成的派生资产许可归属", "审查人", "审查日期", "复核周期"]


def export_all(reg: dict, ch: dict, outdir: str | Path, formats=None) -> dict:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    formats = formats or ALL_FORMATS
    out: dict[str, str] = {}
    prefix = ch["id"]
    layers = render_png.render_layers(reg, ch)

    if "png" in formats:
        p = outdir / f"{prefix}.png"
        render_png.composite(layers).save(p)
        out["png"] = str(p)
    if "svg" in formats:
        p = outdir / f"{prefix}.svg"
        p.write_text(render_svg.render_svg(reg, ch), encoding="utf-8")
        out["svg"] = str(p)
    if "json" in formats:
        p = outdir / f"{prefix}.json"
        p.write_text(json.dumps(ch, ensure_ascii=False, indent=2), encoding="utf-8")
        out["json"] = str(p)

    flat = regmod.flat_layers(reg, ch["parts"], ch["expression"])
    if "layers" in formats:
        d = outdir / f"{prefix}_layers"
        d.mkdir(exist_ok=True)
        manifest = []
        for i, (meta, img) in enumerate(layers):
            fn = f"{i:02d}_{meta['slot']}_{meta['part']}_{meta['layer']}.png"
            img.save(d / fn)
            manifest.append({"index": i, "file": fn, "slot": meta["slot"],
                             "slotOrder": meta["slotOrder"], "part": meta["part"],
                             "layer": meta["layer"], "license": meta["license"]})
        (d / "layers_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        out["layers"] = str(d)

    if "lineart" in formats:
        p = outdir / f"{prefix}_lineart.png"
        cz.extract_lineart(render_png.composite(layers)).save(p)
        out["lineart"] = str(p)

    if "descriptors" in formats:
        # 对齐 Live2D / PSD 工作流的层序与锚点语义（不生成 .moc3 / .psd 二进制）
        psd = {"schema": "aas.psd-layer-order/0.1", "canvas": reg["canvas"],
               "layers": [{"name": f"{i:02d}_{m['slot']}_{m['part']}_{m['layer']}",
                           "order": i, "opacity": 1.0, "visible": True,
                           "license": m["license"]} for i, m in enumerate(flat)]}
        p1 = outdir / f"{prefix}_psd_layer_order.json"
        p1.write_text(json.dumps(psd, ensure_ascii=False, indent=2), encoding="utf-8")
        live2d = {"schema": "aas.live2d-compat-desc/0.1",
                  "note": "层序/锚点/参数描述，供 Cubism Editor 人工绑定；不是 .moc3 模型数据",
                  "anchors": reg["anchors"],
                  "layerOrder": [f"{i:02d}_{m['slot']}_{m['part']}_{m['layer']}" for i, m in enumerate(flat)],
                  "parameters": [{"id": k, "default": v, "kind": "slider"}
                                 for k, v in ch["expression"].items()]}
        p2 = outdir / f"{prefix}_live2d_desc.json"
        p2.write_text(json.dumps(live2d, ensure_ascii=False, indent=2), encoding="utf-8")
        out["descriptors"] = json.dumps([str(p1), str(p2)], ensure_ascii=False)

    if "bom" in formats:
        # 按角色「实际使用」的部件逐行生成许可 BOM，而非复制模板：
        # 导出物携带资产许可证摘要，对应素材入库第六道闸门的留痕要求。
        p = outdir / f"{prefix}_license_bom.csv"
        used = []
        for m in flat:
            if m["part"] in [u["part"] for u in used]:
                continue
            part = regmod.part_by_id(reg, m["part"])
            raw = json.dumps(part, ensure_ascii=False, sort_keys=True)
            used.append({
                "part": m["part"], "label": part["label"], "slot": m["slot"],
                "license": part.get("licenseSpdx", m["license"]),
                "hash": hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12],
                "colorSlots": ",".join(part.get("colorSlots", [])),
                "pack": part.get("_pack", "base"),
                "usage": part.get("_usage", {}),
            })
        with open(p, "w", encoding="utf-8-sig", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=BOM_FIELDS)
            wr.writeheader()
            wr.writerow({
                "条目ID": "REG", "名称": reg.get("name", "部件注册表"), "版本": reg["version"],
                "来源URL": reg.get("_path", "assets/registry.json"),
                "代码许可SPDX": reg.get("licenseSpdx", "待核实"),
                "权重许可": "不适用（无神经网络权重）", "数据许可": "原创图元，无训练数据",
                "许可文本本地留存路径与取得日期": f"compliance/snapshots/；{date.today()}",
                "是否含再分发限制": "否", "是否含copyleft及链路位置": "否",
                "是否要求署名及署名文案": "否", "商用是否允许": "是",
                "是否需签约及合同编号": "否", "训练数据来源与授权凭证": "不适用",
                "生成的派生资产许可归属": "由所用部件许可决定", "审查人": "自动生成",
                "审查日期": str(date.today()), "复核周期": "季度",
            })
            for i, u in enumerate(used, 1):
                wr.writerow({
                    "条目ID": f"PART-{i:02d}", "名称": f"{u['label']}（{u['part']}）",
                    "版本": f"{reg['version']}#{u['hash']}", "来源URL": f"assets/registry.json#{u['slot']}/{u['part']}",
                    "代码许可SPDX": u["license"], "权重许可": "不适用",
                    "数据许可": f"图元原创；色槽 {u['colorSlots'] or '无'}；包 {u['pack']}",
                    "许可文本本地留存路径与取得日期": f"compliance/snapshots/；{date.today()}",
                    "是否含再分发限制": "否" if u["usage"].get("redistribution", True) else "是",
                    "是否含copyleft及链路位置": "否",
                    "是否要求署名及署名文案": "是：需标注创作者" if u["license"] == "CC-BY-4.0" else "否",
                    "商用是否允许": "是" if u["usage"].get("commercial", True) else "否",
                    "是否需签约及合同编号": "否" if u["usage"].get("commercial", True) else "需取得创作者书面授权",
                    "训练数据来源与授权凭证": "不适用",
                    "生成的派生资产许可归属": "可加工" if u["usage"].get("derivative", True) else "禁止改作",
                    "审查人": "自动生成",
                    "审查日期": str(date.today()), "复核周期": "季度",
                })
        out["bom"] = str(p)
    return out
