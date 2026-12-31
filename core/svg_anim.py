"""开放格式分层 SVG 动画：把参数 clip 展开成可编辑的矢量分层帧序列。

**定位**：不生成 `.psd` / `.moc3` 专有二进制，而是给设计师一个能在矢量软件 /
浏览器里打开、逐层编辑、逐帧检查的开放格式动画。绘制顺序、部件授权、层 id
全部沿用 `render_svg` 的事实来源，因此与静态 SVG 导出逐层同构。

**播放机制**：每个帧组挂一条 SMIL `<animate attributeName="opacity">`，
按 keyTimes 离散切换；静态打开时默认显示第 0 帧。SMIL 在主流浏览器可用，
不支持 SMIL 的编辑器仍可手动切换帧组的可见性来逐帧编辑。

**不做**：不重绘、不调模型、不引入骨骼绑定；只是把既有参数采样结果写成矢量序列。
"""
from __future__ import annotations

import json
from pathlib import Path
from xml.sax.saxutils import quoteattr

from . import animation, registry as regmod
from .render_svg import _tag
from .shapes import apply_morph, resolve_color

SCHEMA = "aas.svganim/0.1"


def frame_expressions(clip: dict, ch: dict, stride: int = 1):
    """按 clip 采样，返回 [(帧号, t, expression)]；stride 用于抽稀控制文件体积。"""
    stride = max(1, int(stride))
    fps = max(1, int(clip["fps"]))
    n = animation.frame_count(clip)
    out = []
    for i in range(0, n, stride):
        t = i / fps
        out.append((i, t, animation.sample(clip, t, ch.get("expression"))))
    return out


def _frame_group(reg: dict, ch: dict, expression: dict, fid: int,
                 t: float, prefix: str) -> list[str]:
    lines = [f'  <g id={quoteattr(f"{prefix}_f{fid:03d}")} '
             f'data-frame="{fid}" data-t="{t:.6f}" '
             f'data-expression={quoteattr(json.dumps(expression, sort_keys=True, separators=(",", ":")))}>']
    for meta in regmod.flat_layers(reg, ch["parts"], expression):
        gid = f'{prefix}_f{fid:03d}_{meta["slotOrder"]:02d}_{meta["slot"]}_{meta["part"]}_{meta["layer"]}'
        lines.append(f'    <g id={quoteattr(gid)} data-slot={quoteattr(meta["slot"])} '
                     f'data-part={quoteattr(meta["part"])} data-layer={quoteattr(meta["layer"])} '
                     f'data-license={quoteattr(meta["license"])}>')
        for shape in meta["shapes"]:
            s = apply_morph(shape, expression)
            tag = _tag(s, ch["colors"])
            if tag:
                lines.append("      " + tag)
        lines.append("    </g>")
    lines.append("  </g>")
    return lines


def render_svg_animation(reg: dict, ch: dict, clip: dict, stride: int = 1) -> str:
    errs = animation.validate_clip(clip, reg)
    if errs:
        raise ValueError("clip 校验失败: " + "; ".join(errs))
    w, h = reg["canvas"]["width"], reg["canvas"]["height"]
    frames = frame_expressions(clip, ch, stride)
    n = len(frames)
    dur = float(clip["duration"])
    prefix = f'aas_{clip["id"]}'
    key_times = ";".join(f"{i / n:.6f}" for i in range(n))
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        f'width="{w}" height="{h}" data-schema={quoteattr(SCHEMA)} '
        f'data-clip={quoteattr(clip["id"])} data-fps="{int(clip["fps"])}" '
        f'data-frames="{n}" data-stride="{max(1, int(stride))}">',
        f'  <!-- 开放格式分层动画：{n} 矢量帧 / {dur}s / 绘制顺序与静态 SVG 一致 -->',
        f'  <metadata>{json.dumps({"schema": SCHEMA, "clip": clip["id"],
                                   "fps": int(clip["fps"]), "duration": dur,
                                   "frames": n, "stride": max(1, int(stride)),
                                   "assetVersion": reg["version"]}, sort_keys=True)}</metadata>',
        f'  <rect width="{w}" height="{h}" fill="#ffffff"/>',
    ]
    for k, (fid, t, expr) in enumerate(frames):
        vis = "1" if k == 0 else "0"
        values = ";".join("1" if i == k else "0" for i in range(n))
        lines.append(f'  <g id={quoteattr(f"{prefix}_frame{k:03d}")} '
                     f'opacity="{vis}" data-frame-index="{k}" data-source-frame="{fid}" '
                     f'data-t="{t:.6f}">')
        lines.append(f'    <animate attributeName="opacity" values={quoteattr(values)} '
                     f'keyTimes={quoteattr(key_times)} dur={quoteattr(f"{dur}s")} '
                     f'repeatCount="indefinite" calcMode="discrete"/>')
        lines.extend("  " + x for x in _frame_group(reg, ch, expr, k, t, prefix))
        lines.append("  </g>")
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def validate_svg_animation(svg: str, clip: dict, stride: int = 1) -> list[str]:
    """结构闸门：XML 可解析、帧数/关键帧/SMIL/授权标记齐全。"""
    import xml.etree.ElementTree as ET
    errs = []
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as e:
        return [f"XML 解析失败: {e}"]
    if root.get("data-schema") != SCHEMA:
        errs.append("schema 版本不匹配")
    ns = "{http://www.w3.org/2000/svg}"
    frames = [g for g in root.iter(ns + "g") if g.get("data-frame-index") is not None]
    want = len(frame_expressions(clip, {"expression": regmod.DEFAULT_EXPRESSION}, stride))
    if len(frames) != want:
        errs.append(f"帧组数 {len(frames)} != {want}")
    anims = list(root.iter(ns + "animate"))
    if len(anims) != want:
        errs.append(f"SMIL animate 数 {len(anims)} != {want}")
    for a in anims:
        if a.get("calcMode") != "discrete" or a.get("repeatCount") != "indefinite":
            errs.append("animate 参数不是离散循环")
        vals = (a.get("values") or "").split(";")
        if vals.count("1") != 1:
            errs.append("animate values 未恰好激活一帧")
        if len((a.get("keyTimes") or "").split(";")) != len(vals):
            errs.append("keyTimes 与 values 长度不一致")
    licensed = [g for g in root.iter(ns + "g") if g.get("data-license")]
    if not licensed:
        errs.append("缺少部件授权标记")
    shapes = sum(1 for e in root.iter()
                 if e.tag in {ns + "ellipse", ns + "rect", ns + "polygon", ns + "polyline"})
    if not shapes:
        errs.append("帧内没有矢量图元")
    return errs


def export(reg: dict, ch: dict, clip: dict, out: str | Path, stride: int = 1) -> dict:
    svg = render_svg_animation(reg, ch, clip, stride)
    errs = validate_svg_animation(svg, clip, stride)
    if errs:
        raise ValueError("SVG 动画闸门失败: " + "; ".join(errs))
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(svg, encoding="utf-8")
    return {
        "schema": SCHEMA, "clip": clip["id"], "out": str(p),
        "bytes": len(svg.encode("utf-8")),
        "frames": len(frame_expressions(clip, ch, stride)),
        "stride": max(1, int(stride)), "duration": float(clip["duration"]),
        "validation": errs,
    }
