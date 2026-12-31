"""最小网格 deformer：参数 → 顶点偏移的加权求和，编译为既有 polygon 图元。

对应报告路线三「Live2D/VRM 网格绑定」的**最小可运行内核**：
- 顶点带 per-parameter (dx, dy) 权重（等价线性 blendshape / deformer 权重）
- 三角形可引用色槽，编译后由既有 resolve_color 解析
- 编译结果就是标准 polygon，因此渲染、SVG、几何指纹、上色链路全部复用

**边界**：这不是 Live2D 的 `.moc3` 二进制，也没有纹理 UV、蒙皮或绘制顺序；
只是把「参数驱动顶点」这层语义用零依赖的方式落进现有 DSL。
"""
from __future__ import annotations

from . import shapes

MESH_PARAMS = ("blink", "gazeX", "gazeY", "smile", "browRaise", "headTilt")


def param_value(param: str, expression: dict) -> float:
    """参数值域：比例型 [0,1]，方向型 [-1,1]，与 shapes._param_t 一致。"""
    v = float(expression.get(param, 0.0))
    if param in shapes.RANGE_01:
        return shapes.clamp(v, 0.0, 1.0)
    if param in shapes.RANGE_SIGNED:
        return shapes.clamp(v, -1.0, 1.0)
    return shapes.clamp(v, 0.0, 1.0)


def deform_vertices(mesh: dict, expression: dict) -> list[list[float]]:
    """v' = v + Σ_param w_param(param) · (dx,dy)；curve 可选，作用于权重强度。"""
    verts = mesh["vertices"]
    weights = mesh.get("weights", [[] for _ in verts])
    out = []
    for i, (x, y) in enumerate(verts):
        dx = dy = 0.0
        for w in weights[i] if i < len(weights) else ():
            p = w["param"]
            t = param_value(p, expression)
            # 可选曲线：与图元层 morph.curve 同一份语义（signed 归一化）
            curve = w.get("curve")
            if curve:
                u = (t + 1.0) / 2.0 if p in shapes.RANGE_SIGNED else t
                t = shapes.curve_value(curve.get("stops", []), u,
                                       curve.get("interp", "smooth"))
            dx += float(w.get("dx", 0)) * t
            dy += float(w.get("dy", 0)) * t
        out.append([x + dx, y + dy])
    return out


def compile_mesh(mesh: dict, expression: dict) -> list[dict]:
    """把网格编译为 polygon 图元序列（每三角形一个），供既有渲染链路直接消费。"""
    v = deform_vertices(mesh, expression)
    out = []
    for tri in mesh["triangles"]:
        idx = tri[:3]
        pts = [v[i] for i in idx]
        out.append({
            "type": "polygon", "points": [[round(x, 4), round(y, 4)] for x, y in pts],
            "fill": tri[3] if len(tri) > 3 else "$skin",
            "stroke": tri[4] if len(tri) > 4 else "none",
            "stroke_width": tri[5] if len(tri) > 5 else 1,
            "opacity": mesh.get("opacity", 1.0),
            "_mesh": True,
        })
    return out


def validate_mesh(mesh: dict, color_slots: list | None = None) -> list[str]:
    """网格入库闸门：顶点、三角形索引、权重长度、参数白名单、色槽、曲线。"""
    errs = []
    verts = mesh.get("vertices")
    tris = mesh.get("triangles")
    if not isinstance(verts, list) or len(verts) < 3:
        errs.append("mesh.vertices 至少需 3 个顶点")
        verts = verts if isinstance(verts, list) else []
    for i, p in enumerate(verts):
        if not (isinstance(p, (list, tuple)) and len(p) == 2
                and all(isinstance(x, (int, float)) for x in p)):
            errs.append(f"顶点 {i} 非 [x,y] 数值")
    if not isinstance(tris, list) or not tris:
        errs.append("mesh.triangles 不能为空")
        tris = tris if isinstance(tris, list) else []
    for i, tri in enumerate(tris):
        if not isinstance(tri, list) or len(tri) < 3:
            errs.append(f"三角形 {i} 格式错误")
            continue
        for j in tri[:3]:
            if not isinstance(j, int) or not (0 <= j < len(verts)):
                errs.append(f"三角形 {i} 顶点索引越界: {j}")
        if len(tri) > 3 and isinstance(tri[3], str) and tri[3].startswith("$"):
            if color_slots is not None and tri[3][1:] not in color_slots:
                errs.append(f"三角形 {i} 引用未声明色槽 {tri[3]}")
    weights = mesh.get("weights", [])
    if weights and len(weights) != len(verts):
        errs.append(f"weights 长度 {len(weights)} != 顶点数 {len(verts)}")
    for i, ws in enumerate(weights):
        if not isinstance(ws, list):
            errs.append(f"权重 {i} 非列表")
            continue
        for w in ws:
            if not isinstance(w, dict) or w.get("param") not in MESH_PARAMS:
                errs.append(f"权重 {i} 参数不在白名单: {w}")
                continue
            for e in shapes.validate_morph_curve({"morph": {"curve": w["curve"]}}) if w.get("curve") else []:
                errs.append(f"权重 {i} 曲线: {e}")
    if "opacity" in mesh and not (0 <= float(mesh["opacity"]) <= 1):
        errs.append("mesh.opacity 需在 [0,1]")
    return errs


def mesh_summary(mesh: dict, expression: dict) -> dict:
    """可复现的网格变形摘要，供跨运行时契约比对。"""
    v = deform_vertices(mesh, expression)
    return {
        "vertexCount": len(v), "triangleCount": len(mesh["triangles"]),
        "vertices": [[round(x, 4), round(y, 4)] for x, y in v],
        "bbox": [round(min(p[0] for p in v), 4), round(min(p[1] for p in v), 4),
                 round(max(p[0] for p in v), 4), round(max(p[1] for p in v), 4)],
        "compiledShapes": len(compile_mesh(mesh, expression)),
    }
