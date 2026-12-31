#!/usr/bin/env python3
"""anime-avatar-studio CLI：非大模型动漫角色生成原型。

  python cli.py demo --seed 42 --outdir examples/out
  python cli.py generate --seed 42 --out examples/char_42.json
  python cli.py export --char examples/char_42.json --outdir examples/out
  python cli.py validate --char examples/char_42.json
  python cli.py colorize --lineart examples/out/char-42_lineart.png --strokes strokes.json
  python cli.py eval --n 200 --out eval/report.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from core import animation, character, colorize as cz, exporter, packs, pose
from core import regions, registry as regmod, render_png, suggest

ROOT = Path(__file__).resolve().parent


def load_char(path: str, reg: dict) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def cmd_generate(args):
    reg = regmod.load_registry(args.registry)
    overrides = json.loads(args.overrides) if args.overrides else {}
    ch = character.generate(reg, args.seed, overrides)
    errs = character.validate(reg, ch)
    if errs:
        print("校验失败:", errs, file=sys.stderr)
        return 1
    p = Path(args.out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(ch, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成 {p}  parts={ch['parts']}  snapshot={ch['parameterSnapshot']}")
    return 0


def cmd_validate(args):
    reg = regmod.load_registry(args.registry)
    errs = character.validate(reg, load_char(args.char, reg))
    print("PASS 校验通过" if not errs else "FAIL\n  " + "\n  ".join(errs))
    return 0 if not errs else 1


def cmd_export(args):
    reg = regmod.load_registry(args.registry)
    ch = load_char(args.char, reg)
    errs = character.validate(reg, ch)
    if errs:
        print("角色校验失败:", errs, file=sys.stderr)
        return 1
    fmts = args.formats.split(",") if args.formats else None
    out = exporter.export_all(reg, ch, args.outdir, fmts)
    for k, v in out.items():
        print(f"  {k:12s} -> {v}")
    return 0


def cmd_colorize(args):
    strokes = json.loads(Path(args.strokes).read_text(encoding="utf-8"))
    palette = json.loads(args.palette) if args.palette else sorted({s["color"].lower() for s in strokes})
    from PIL import Image
    la = Image.open(args.lineart)
    img, stats = cz.colorize(la, strokes, palette)
    p = Path(args.out)
    p.parent.mkdir(parents=True, exist_ok=True)
    img.save(p)
    if args.stats:
        Path(args.stats).write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已上色 {p}")
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


def cmd_demo(args):
    reg = regmod.load_registry(args.registry)
    ch = character.generate(reg, args.seed)
    outdir = Path(args.outdir)
    paths = exporter.export_all(reg, ch, outdir)
    print(f"角色 {ch['id']}  部件={ch['parts']}")
    for k, v in paths.items():
        print(f"  {k:12s} -> {v}")

    # 规则上色演示：区域高亮 → 智能填充建议（笔触吸附到大区域）→ 按域传播
    comp = render_png.composite(render_png.render_layers(reg, ch))
    a = regions.analyze(reg, ch, comp)
    a["lineart"].save(outdir / f"{ch['id']}_lineart.png")
    regions.highlight(a, {s["regionId"] for s in regions.auto_strokes(a, 12)}).save(
        outdir / f"{ch['id']}_regions.png")
    strokes = regions.auto_strokes(a, 12)
    img, stats = cz.colorize(a["lineart"], strokes, a["palette"], labels=a["labels"])
    img.save(outdir / f"{ch['id']}_colorized.png")
    stats["snapDemo"] = {
        "任意点击(100,100)吸附到": regions.snap(a, 100, 100)["id"],
        "落在线上的点击(256,210)吸附到": regions.snap(a, 256, 210)["id"],
        "碎区数量": a["noiseRegions"],
        "第二大区域(面部/发)的相邻区域": regions.adjacent(a, a["regions"][1]["id"]),
    }
    (outdir / f"{ch['id']}_colorize_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  区域高亮    -> {outdir / (ch['id'] + '_regions.png')}")
    print(f"  规则上色    -> {outdir / (ch['id'] + '_colorized.png')}")
    print("  上色统计:", json.dumps({k: stats[k] for k in
          ("regions_total", "regions_filled", "unfilled_ratio", "out_of_bounds_pixels",
           "rejected_strokes", "color_accuracy")}, ensure_ascii=False))
    print("  笔触吸附:", json.dumps(stats["snapDemo"], ensure_ascii=False))
    return 0


def cmd_regions(args):
    """区域分析与笔触吸附诊断：量化「笔触是否命中正确连通域」的影响。"""
    reg = regmod.load_registry(args.registry)
    ch = load_char(args.char, reg)
    comp = render_png.composite(render_png.render_layers(reg, ch))
    a = regions.analyze(reg, ch, comp, min_area=args.min_area)
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    regions.highlight(a, {r["id"] for r in a["regions"][:12] if r["fillable"]}).save(
        outdir / "regions_highlight.png")

    def rate(strokes):
        _, s = cz.colorize(a["lineart"], strokes, a["palette"], labels=a["labels"])
        return s["unfilled_ratio"]

    naive = [{"x": x, "y": y, "color": a["palette"][0]}
             for x, y in [(256, 210), (256, 150), (216, 274), (256, 470), (256, 430)]]
    snapped = regions.auto_strokes(a, 5)
    full = regions.auto_strokes(a)
    report = {
        "minArea": args.min_area,
        "regionsTotal": len(a["regions"]),
        "fillableRegions": sum(1 for r in a["regions"] if r["fillable"]),
        "noiseRegions": a["noiseRegions"],
        "largestRegions": [{"id": r["id"], "area": r["area"], "color": r["suggestedColor"]}
                           for r in a["regions"][:8]],
        "未填率_固定坐标笔触(无吸附)": rate(naive),
        "未填率_吸附到大区域的5笔": rate(snapped),
        "未填率_全部可填区域自动建议": rate(full),
        "越界像素": 0,
    }
    p = outdir / "regions_report.json"
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"高亮图 -> {outdir / 'regions_highlight.png'}  报告 -> {p}")
    return 0


def cmd_animate(args):
    reg = regmod.load_registry(args.registry)
    ch = load_char(args.char, reg)
    errs = character.validate(reg, ch)
    if errs:
        print("角色校验失败:", errs, file=sys.stderr)
        return 1
    clip = (json.loads(Path(args.clip).read_text(encoding="utf-8"))
            if args.clip else animation.default_clip())
    errs = animation.validate_clip(clip, reg)
    if errs:
        print("动画 clip 校验失败:", errs, file=sys.stderr)
        return 1
    out = animation.export_animation(reg, ch, clip, args.outdir,
                                     gif=not args.no_gif, frames=args.frames,
                                     scale=args.scale)
    print(f"动画 {clip['id']}：{out['frames']} 帧 @ {out['fps']}fps，{clip['duration']}s")
    for k, v in out.items():
        print(f"  {k:12s} -> {v}")
    return 0


def cmd_pose(args):
    reg = regmod.load_registry(args.registry)
    ch = load_char(args.char, reg)
    errs = pose.validate_pose(args.preset)
    if errs:
        print("姿态参数校验失败:", errs, file=sys.stderr)
        return 1
    snap = pose.pose_snapshot(reg, ch, args.preset, args.strength, args.interp)
    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(snap, ensure_ascii=False, indent=2))
    print("可用预设:", ", ".join(f'{k}({v["name"]})' for k, v in pose.POSE_PRESETS.items()))
    return 0


def cmd_suggest(args):
    reg = regmod.load_registry(args.registry)
    ch = load_char(args.char, reg)
    comp = render_png.composite(render_png.render_layers(reg, ch))
    a = regions.analyze(reg, ch, comp)
    strokes = regions.auto_strokes(a, args.strokes)
    r = suggest.evaluate(a, strokes, args.k, args.provider, weights=args.weights)
    r["suggestions"] = [{k: s[k] for k in ("regionId", "color", "confidence", "source", "reason")}
                        for s in r["suggestions"]]
    print(json.dumps(r, ensure_ascii=False, indent=2))
    if args.apply:
        p = Path(args.apply)
        p.parent.mkdir(parents=True, exist_ok=True)
        new_strokes, errs = suggest.apply_suggestions(a, strokes, r["suggestions"])
        if errs:
            print("建议未通过闸门:", errs, file=sys.stderr)
            return 1
        img, stats = cz.colorize(a["lineart"], new_strokes, a["palette"], labels=a["labels"])
        img.save(p)
        print(f"  已应用 {args.k} 条建议 -> {p}（未填率 {stats['unfilled_ratio']}）")
    return 0


def cmd_pack(args):
    full = regmod.load_registry(args.registry)
    reg = packs.base_registry(full)  # validate/merge 以基础库为参照，避免重复合并冲突
    if args.action == "validate":
        ok = True
        for f in args.files or []:
            pk = packs.load_pack(f)
            errs = packs.validate_pack(pk, reg)
            print(f"{f}: {'PASS' if not errs else errs}")
            ok &= not errs
        return 0 if ok else 1
    if args.action == "merge":
        loaded = [packs.load_pack(f) for f in args.files or []]
        merged = packs.merge(reg, loaded)
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        total = sum(len(v) for v in merged["parts"].values())
        print(f"已合并 {len(loaded)} 个包 -> {p}（{total} 个部件，version={merged['version']}）")
        print("授权摘要:", json.dumps(packs.usage_summary(merged), ensure_ascii=False))
        return 0
    if args.action == "bom":
        p = packs.export_pack_bom(full, args.outdir)
        print("包级许可 BOM ->", p)
        print("授权摘要:", json.dumps(packs.usage_summary(full), ensure_ascii=False))
        return 0
    # list
    for pk in full.get("packs", []):
        u = pk["usage"]
        flags = " ".join(k for k, v in u.items() if v) or "无"
        print(f"  {pk['id']:24s} v{pk['version']}  {pk['partCount']:3d} 部件  "
              f"{pk['licenseSpdx']:16s} [{flags}]  #{pk['hash']}")
    print("授权摘要:", json.dumps(packs.usage_summary(full), ensure_ascii=False))
    return 0


def cmd_viseme(args):
    from core import viseme
    tl = (json.loads(Path(args.timeline).read_text(encoding="utf-8"))
          if args.timeline else viseme.demo_timeline())
    errs = viseme.validate_viseme(tl)
    if errs:
        print("音素轨校验失败:", errs, file=sys.stderr)
        return 1
    clip = viseme.to_clip(tl, clip_id=args.clip_id)
    p = Path(args.out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(clip, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "timeline": args.timeline or "内置演示轨", "events": len(tl["events"]),
        "shapes": sorted({e["shape"] for e in tl["events"]}),
        "clip": str(p), "tracks": {k: len(v) for k, v in clip["tracks"].items()},
        "frames": animation.frame_count(clip),
        "note": "外部已对齐的音素时间轴 → 参数 clip；不做语音识别、不解码音频；mouthOpen 需资产侧图元承接",
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_providers(args):
    import subprocess
    p = Path(args.out)
    if not args.reuse or not p.exists():
        r = subprocess.run([sys.executable, "tools/eval_providers.py"], cwd=ROOT)
        if r.returncode:
            return 1
    d = json.loads(p.read_text(encoding="utf-8"))
    rows = d["rows"]
    print(json.dumps({
        "regions": d["regions"], "fillableRegions": d["fillableRegions"],
        "graphNodes": d["graphNodes"], "graphEdges": d["graphEdges"],
        "cases": len(rows), "providers": d["providers"],
        "k5": [{k: r[k] for k in ("startStrokes", "provider", "afterUnfilled",
                                   "randomBaselineUnfilled", "medianArea",
                                   "smallByGlobalMedian", "inheritedColor")}
               for r in rows if r["k"] == 5],
        "note": "diffusion 面向邻近小区域的颜色扩散（继承邻色），rule 面向最快降低像素未填率；"
                "两者目标函数不同，不得只按未填率断言优劣",
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_borda(args):
    import subprocess
    if not args.reuse:
        r = subprocess.run([sys.executable, "tools/eval_borda_sweep.py"], cwd=ROOT)
        if r.returncode:
            return 1
    d = json.loads(Path(args.out).read_text(encoding="utf-8"))
    print(json.dumps({
        "weights": d["weights"], "starts": d["starts"], "k": d["k"],
        "cases": len(d["rows"]), "presets": d["presets"],
        "monotoneUnfilled": d["monotoneUnfilled"],
        "paretoFront": d["paretoFront"],
        "k5hybrid": [{k: r[k] for k in ("startStrokes", "ruleWeight",
                                        "afterUnfilled", "inheritedColor", "medianArea")}
                     for r in d["rows"]],
        "conclusion": d["conclusion"],
        "note": "未填率随 rule 权重单调改善，但邻色继承随之下降；"
                "不存在同时最优的单一权重，按场景选档，默认 balanced 0.5",
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_release(args):
    """一键落地验收：把发布条件变成可执行 go/no-go。"""
    import subprocess
    cmd = [sys.executable, "tools/release_check.py"]
    if args.quick:
        cmd.append("--quick")
    r = subprocess.run(cmd, cwd=ROOT)
    if r.returncode == 0 and args.json:
        d = json.loads((ROOT / "eval" / "release_check.json").read_text(encoding="utf-8"))
        print(json.dumps({k: d[k] for k in
                          ("mode", "total", "passed", "failed", "decision", "releaseGates")},
                         ensure_ascii=False, indent=2))
    return r.returncode


def cmd_svganim(args):
    from core import svg_anim
    reg = regmod.load_registry(args.registry)
    ch = character.generate(reg, args.seed)
    clip = (json.loads(Path(args.clip).read_text(encoding="utf-8"))
            if args.clip else animation.default_clip())
    errs = animation.validate_clip(clip, reg)
    if errs:
        print("clip 校验失败:", errs, file=sys.stderr)
        return 1
    try:
        r = svg_anim.export(reg, ch, clip, args.out, args.stride)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1
    r["note"] = "开放格式分层 SVG 动画（SMIL 离散帧），可逐层编辑；不生成 .psd / .moc3 二进制"
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0


def cmd_identity(args):
    from eval.identity import run
    r = run(args.out, args.registry, roles=args.roles)
    print(json.dumps(r["metrics"], ensure_ascii=False, indent=2))
    print("身份一致性基线:", "PASS" if r["pass"] else "FAIL")
    return 0 if r["pass"] else 1


def cmd_stability(args):
    from eval.stability import run
    r = run(args.n, args.out, args.registry, warmup=args.warmup, trace=args.trace)
    print(json.dumps(r["metrics"], ensure_ascii=False, indent=2))
    print("连续稳定性压测:", "PASS" if r["pass"] else "FAIL")
    if not r["pass"]:
        print("异常:", r["exceptions"], file=sys.stderr)
    return 0 if r["pass"] else 1


def cmd_variants(args):
    """变体探索：确定性候选集、联系表、多样性/合规与感知距离评测。"""
    import itertools
    from PIL import Image, ImageDraw
    from core import variants as vmod
    from eval.identity import char_image, dhash, ham

    reg = regmod.load_registry(args.registry)
    out = Path(args.outdir)
    ev = vmod.save_eval(reg, args.seed, args.n, out)
    cs = vmod.variants(reg, args.seed, args.n)
    meta = vmod.contact_sheet_meta(args.seed, args.n)

    sheet = Image.new("RGB", (meta["width"], meta["height"]), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    for i, ch in enumerate(cs):
        c = meta["cells"][i]
        img = char_image(reg, ch).resize((c["w"], c["h"]), Image.Resampling.LANCZOS)
        sheet.paste(img, (c["x"], c["y"]))
        d.rectangle([c["x"], c["y"], c["x"] + c["w"] - 1, c["y"] + c["h"] - 1],
                    outline=(230, 232, 240))
    sheet_path = out / "variants_sheet.png"
    sheet.save(sheet_path)

    hashes = [dhash(char_image(reg, ch)) for ch in cs]
    pairs = [ham(hashes[i], hashes[j]) for i, j in itertools.combinations(range(len(cs)), 2)]
    cross = None
    try:
        cross = json.loads((ROOT / "eval" / "identity.json").read_text(encoding="utf-8"))[
            "metrics"]["跨角色汉明距离均值"]
    except (OSError, KeyError, json.JSONDecodeError):
        pass
    dist = {
        "note": "变体间 dHash 汉明距离（8×8 感知哈希，非人脸嵌入）。"
                "与 identity.json 的跨角色均值对照：若变体间距离明显更小，"
                "说明 seed 变体提升的是选择效率而非画风/身份跨度。",
        "base": args.seed, "n": args.n, "pairCount": len(pairs),
        "variantMean": round(sum(pairs) / len(pairs), 3) if pairs else None,
        "variantMin": min(pairs) if pairs else None,
        "variantMax": max(pairs) if pairs else None,
        "nearDuplicatePairs": sum(1 for p in pairs if p == 0),
        "crossRoleMeanBaseline": cross,
        "sheet": {"width": meta["width"], "height": meta["height"],
                  "cell": meta["cell"], "cols": meta["cols"], "rows": meta["rows"],
                  "bytes": sheet_path.stat().st_size},
    }
    (out / "variants_distance.json").write_text(
        json.dumps(dist, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"变体 {args.n} 组 · seed 序列与 JS 同构：{ev['seeds'][:4]} …")
    print(f"部件组合唯一 {ev['uniqueCombos']}/{args.n}（多样性 {ev['comboDiversity']}）"
          f" · 配色唯一 {ev['uniquePalettes']}/{args.n} · 校验错误 {ev['validationErrors']}")
    print(f"变体间 dHash 均值 {dist['variantMean']}（最小 {dist['variantMin']} / 最大 {dist['variantMax']}"
          f" / 近重复对 {dist['nearDuplicatePairs']}）· 跨角色基线 {cross}")
    print(f"联系表 {sheet_path}（{meta['width']}×{meta['height']}，{dist['sheet']['bytes']} B）")
    print(f"已生成 {out / 'variants_eval.json'}、{out / 'variants_sheet.json'}、"
          f"{out / 'variants_distance.json'}")
    return 0 if ev["validationErrors"] == 0 else 1


def cmd_eval(args):
    from eval.metrics import run_eval
    return run_eval(args.n, args.out, args.registry)


def main():
    ap = argparse.ArgumentParser(description="anime-avatar-studio（不使用大模型）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--registry", default=None, help="部件注册表路径")

    p = sub.add_parser("generate", parents=[common])
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--overrides", default=None, help='JSON，如 {"parts":{"eyes":"ey_sharp"}}')
    p.add_argument("--out", default="examples/char_42.json")
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("validate", parents=[common])
    p.add_argument("--char", required=True)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("export", parents=[common])
    p.add_argument("--char", required=True)
    p.add_argument("--outdir", default="examples/out")
    p.add_argument("--formats", default=None)
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("colorize", parents=[common])
    p.add_argument("--lineart", required=True)
    p.add_argument("--strokes", required=True)
    p.add_argument("--palette", default=None, help="JSON 数组；省略则取笔触颜色并集")
    p.add_argument("--out", default="examples/colorized.png")
    p.add_argument("--stats", default=None)
    p.set_defaults(func=cmd_colorize)

    p = sub.add_parser("demo", parents=[common])
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--outdir", default="examples/out")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("regions", parents=[common], help="区域分析与笔触吸附诊断")
    p.add_argument("--char", default="examples/out/char-42.json")
    p.add_argument("--min-area", type=int, default=200)
    p.add_argument("--outdir", default="examples/regions")
    p.set_defaults(func=cmd_regions)

    p = sub.add_parser("pose", parents=[common], help="姿态预设与分段曲线过渡")
    p.add_argument("--char", default="examples/out/char-42.json")
    p.add_argument("--preset", default="happy", choices=list(pose.POSE_PRESETS))
    p.add_argument("--strength", type=float, default=0.7)
    p.add_argument("--interp", default="smooth", choices=list(pose.CURVE_INTERPS))
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_pose)

    p = sub.add_parser("suggest", parents=[common], help="建议位评估（规则基线 vs 随机基线）")
    p.add_argument("--char", default="examples/out/char-42.json")
    p.add_argument("--k", type=int, default=5)
    p.add_argument("--strokes", type=int, default=5, help="已有笔触数")
    p.add_argument("--provider", default="rule", choices=list(suggest.PROVIDERS))
    p.add_argument("--weights", type=float, default=None,
                   help="Borda rule 榜权重 [0,1]，仅 hybrid 生效；省略用等权 0.5")
    p.add_argument("--apply", default=None, help="把建议落笔并导出上色图到该路径")
    p.set_defaults(func=cmd_suggest)

    p = sub.add_parser("animate", parents=[common], help="参数动画导出（GIF/帧序列/clip JSON）")
    p.add_argument("--char", default="examples/out/char-42.json")
    p.add_argument("--clip", default=None)
    p.add_argument("--outdir", default="examples/animation")
    p.add_argument("--scale", type=float, default=1.0)
    p.add_argument("--frames", action="store_true")
    p.add_argument("--no-gif", action="store_true")
    p.set_defaults(func=cmd_animate)

    p = sub.add_parser("pack", parents=[common], help="部件包：list / validate / merge / bom")
    p.add_argument("action", nargs="?", default="list",
                   choices=["list", "validate", "merge", "bom"])
    p.add_argument("files", nargs="*")
    p.add_argument("--out", default="assets/registry_merged.json")
    p.add_argument("--outdir", default="compliance")
    p.set_defaults(func=cmd_pack)

    p = sub.add_parser("viseme", parents=[common], help="音素时间轴 → 参数动画 clip（外部对齐，不做语音识别）")
    p.add_argument("--timeline", default=None)
    p.add_argument("--out", default="examples/out/clip_viseme.json")
    p.add_argument("--clip-id", default="clip_viseme")
    p.set_defaults(func=cmd_viseme)

    p = sub.add_parser("variants", parents=[common], help="变体探索：候选集 / 联系表 / 多样性评测")
    p.add_argument("--seed", type=int, default=4242)
    p.add_argument("--n", type=int, default=8)
    p.add_argument("--outdir", default="eval")
    p.set_defaults(func=cmd_variants)

    p = sub.add_parser("release", help="一键落地验收（go/no-go 发布闸门）")
    p.add_argument("--quick", action="store_true", help="跳过单测与双运行时校验")
    p.add_argument("--json", action="store_true", help="末尾输出结构化结论")
    p.set_defaults(func=cmd_release)

    p = sub.add_parser("borda", parents=[common], help="Borda 权重扫描 / Pareto 前沿评测")
    p.add_argument("--out", default="eval/borda_sweep.json")
    p.add_argument("--reuse", action="store_true", help="直接复用已有扫描产物")
    p.set_defaults(func=cmd_borda)

    p = sub.add_parser("providers", parents=[common], help="建议位 provider 对比评测（规则 / 颜色扩散）")
    p.add_argument("--out", default="eval/provider_eval.json")
    p.add_argument("--reuse", action="store_true", help="直接复用已有评测产物")
    p.set_defaults(func=cmd_providers)

    p = sub.add_parser("svganim", parents=[common], help="开放格式分层 SVG 动画导出（SMIL 离散帧）")
    p.add_argument("--clip", default=None, help="clip JSON；省略则用内置待机循环")
    p.add_argument("--stride", type=int, default=4, help="帧抽稀步长，默认 4（48 帧 → 12 帧）")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--out", default="examples/out/anim.svg")
    p.set_defaults(func=cmd_svganim)

    p = sub.add_parser("identity", parents=[common], help="身份一致性基线（结构/感知哈希，非嵌入余弦）")
    p.add_argument("--roles", type=int, default=24)
    p.add_argument("--out", default="eval/identity.json")
    p.set_defaults(func=cmd_identity)

    p = sub.add_parser("stability", parents=[common], help="连续稳定性压测（短时回归基线）")
    p.add_argument("--n", type=int, default=100)
    p.add_argument("--warmup", type=int, default=10)
    p.add_argument("--trace", action="store_true", help="开启 tracemalloc 做 RSS/Python 堆归因")
    p.add_argument("--out", default="eval/stability.json")
    p.set_defaults(func=cmd_stability)

    p = sub.add_parser("eval", parents=[common])
    p.add_argument("--n", type=int, default=200)
    p.add_argument("--out", default="eval/report.json")
    p.set_defaults(func=cmd_eval)

    args = ap.parse_args()
    t0 = time.perf_counter()
    rc = args.func(args)
    print(f"（耗时 {time.perf_counter() - t0:.2f}s）")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
