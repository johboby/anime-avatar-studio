"""SVG 分层导出：与 PNG 共用同一份图元 DSL，输出可编辑矢量路径。"""
from __future__ import annotations

from xml.sax.saxutils import escape, quoteattr

from . import registry as regmod
from .shapes import apply_morph, resolve_color


def _tag(shape: dict, colors: dict) -> str:
    t = shape["type"]
    fill = resolve_color(shape.get("fill"), colors) or "none"
    stroke = resolve_color(shape.get("stroke"), colors)
    sw = shape.get("stroke_width", 1)
    op = shape.get("opacity", 1.0)
    attrs = [f'fill={quoteattr(fill)}']
    if stroke:
        attrs += [f'stroke={quoteattr(stroke)}', f'stroke-width="{sw}"',
                  'stroke-linejoin="round"', 'stroke-linecap="round"']
    if op != 1.0:
        attrs.append(f'opacity="{op}"')
    a = " ".join(attrs)
    if t == "ellipse":
        x1, y1, x2, y2 = shape["bbox"]
        return f'<ellipse cx="{(x1+x2)/2:.2f}" cy="{(y1+y2)/2:.2f}" rx="{abs(x2-x1)/2:.2f}" ry="{abs(y2-y1)/2:.2f}" {a}/>'
    if t == "rect":
        x1, y1, x2, y2 = shape["bbox"]
        return f'<rect x="{min(x1,x2):.2f}" y="{min(y1,y2):.2f}" width="{abs(x2-x1):.2f}" height="{abs(y2-y1):.2f}" {a}/>'
    pts = " ".join(f"{x:.2f},{y:.2f}" for x, y in shape.get("points", []))
    if t == "polygon":
        return f'<polygon points="{pts}" {a}/>'
    if t == "polyline":
        return f'<polyline points="{pts}" fill="none" stroke={quoteattr(stroke or fill)} stroke-width="{sw}" stroke-linejoin="round" stroke-linecap="round"/>'
    return ""


def render_svg(reg: dict, ch: dict) -> str:
    w, h = reg["canvas"]["width"], reg["canvas"]["height"]
    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
             f'  <!-- schema={escape(ch["schema"])} seed={ch["seed"]} assetVersion={escape(ch["assetVersion"])} -->',
             f'  <rect width="{w}" height="{h}" fill="#ffffff"/>']
    for meta in regmod.flat_layers(reg, ch["parts"], ch["expression"]):
        gid = f'{meta["slotOrder"]:02d}_{meta["slot"]}_{meta["part"]}_{meta["layer"]}'
        lines.append(f'  <g id={quoteattr(gid)} data-slot={quoteattr(meta["slot"])} '
                     f'data-part={quoteattr(meta["part"])} data-layer={quoteattr(meta["layer"])} '
                     f'data-license={quoteattr(meta["license"])}>')
        for shape in meta["shapes"]:
            s = apply_morph(shape, ch["expression"])
            tag = _tag(s, ch["colors"])
            if tag:
                lines.append("    " + tag)
        lines.append("  </g>")
    lines.append("</svg>")
    return "\n".join(lines) + "\n"
