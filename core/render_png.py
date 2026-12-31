"""PNG 分层渲染：一份图元 DSL → 多个 RGBA 图层 → 合成图。"""
from __future__ import annotations

from PIL import Image, ImageDraw

from . import registry as regmod
from .shapes import apply_morph, resolve_color


def _to_rgba(hex_color: str, alpha: int = 255):
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def _draw_shape(draw: ImageDraw.ImageDraw, shape: dict, colors: dict, line_only: bool = False):
    t = shape["type"]
    fill = None if line_only else resolve_color(shape.get("fill"), colors)
    stroke = resolve_color(shape.get("stroke"), colors)
    width = max(1, int(shape.get("stroke_width", 1)))
    alpha = int(float(shape.get("opacity", 1.0)) * 255)
    fc = _to_rgba(fill, alpha) if fill else None
    sc = _to_rgba(stroke) if stroke else None
    if t == "ellipse":
        b = [round(v) for v in shape["bbox"]]
        draw.ellipse(b, fill=fc, outline=sc, width=width)
    elif t == "rect":
        b = [round(v) for v in shape["bbox"]]
        draw.rectangle(b, fill=fc, outline=sc, width=width)
    elif t == "polygon":
        pts = [(round(x), round(y)) for x, y in shape["points"]]
        draw.polygon(pts, fill=fc)
        if sc:
            draw.line(pts + [pts[0]], fill=sc, width=width, joint="curve")
    elif t == "polyline":
        pts = [(round(x), round(y)) for x, y in shape["points"]]
        draw.line(pts, fill=sc or fc, width=width, joint="curve")
    else:
        raise ValueError(f"未知图元类型: {t}")


def render_layers(reg: dict, ch: dict, line_only: bool = False):
    """返回 [(layer_meta, RGBA Image)]，顺序即绘制顺序。"""
    w, h = reg["canvas"]["width"], reg["canvas"]["height"]
    colors = ch["colors"]
    expression = ch["expression"]
    result = []
    for meta in regmod.flat_layers(reg, ch["parts"], ch["expression"]):
        layer_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        for shape in meta["shapes"]:
            s = apply_morph(shape, expression)
            # 每个图元独立 overlay，保证 opacity 不互相污染
            overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            d = ImageDraw.Draw(overlay)
            if line_only:
                s = {**s, "opacity": 1.0}
            _draw_shape(d, s, colors, line_only=line_only)
            layer_img = Image.alpha_composite(layer_img, overlay)
        result.append((meta, layer_img))
    return result


def composite_lineart(layers) -> Image.Image:
    """线稿专用合成：先叠所有描边，再统一铺白底，避免逐层白底覆盖前层。"""
    w, h = layers[0][1].size
    ink = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for _, img in layers:
        ink = Image.alpha_composite(ink, img)
    out = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    return Image.alpha_composite(out, ink).convert("RGB")


def composite(layers) -> Image.Image:
    w, h = layers[0][1].size
    out = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    for _, img in layers:
        out = Image.alpha_composite(out, img)
    return out.convert("RGB")
