#!/usr/bin/env python3
"""开放交付格式对照矩阵：把本轮资料复核结论落成可复查的结构化产物。

只做事实对照，不替用户做格式选型判断；「本项目状态」一栏对应
anime-avatar-studio 当前实现，便于审计哪些承诺已兑现。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ROWS = [
    {
        "format": "分层静态 SVG",
        "standard": "W3C SVG（<g> + data-* 元数据）",
        "zeroDependency": True,
        "browserNative": True,
        "layerEditable": True,
        "licenseMetadata": True,
        "color": "无限制（RGB）",
        "animation": False,
        "projectStatus": "已实现：render_svg + 许可 BOM",
        "bestFor": "静态交付、矢量软件继续编辑",
        "limit": "无时间轴，动画需外部驱动",
    },
    {
        "format": "分层 SVG 动画（SMIL）",
        "standard": "SVG + SMIL <animate>（Chrome 45 弃用计划已中止）",
        "zeroDependency": True,
        "browserNative": True,
        "layerEditable": True,
        "licenseMetadata": True,
        "color": "无限制（RGB）",
        "animation": True,
        "projectStatus": "已实现：core/svg_anim.py，aas.svganim/0.1",
        "bestFor": "可逐帧逐层编辑的开放动画交付",
        "limit": "帧数×图层数决定文件体积；不支持 SMIL 的编辑器需手动切帧组",
    },
    {
        "format": "APNG",
        "standard": "W3C PNG 第三版（2025-06-24 Recommendation，11.3.6 acTL/fcTL/fdAT）",
        "zeroDependency": True,
        "browserNative": True,
        "layerEditable": False,
        "licenseMetadata": False,
        "color": "真彩 + 8bit alpha",
        "animation": True,
        "projectStatus": "已实现：全帧 + 局部帧差分（apngdelta），首帧 IDAT 静态降级",
        "bestFor": "贴纸/表情等短动画，需透明与真彩",
        "limit": "帧是画布更新指令，逐帧抽取必须应用 dispose_op/blend_op；无层信息",
    },
    {
        "format": "GIF89a",
        "standard": "GIF89a（LZW + GCE + 可选局部色表）",
        "zeroDependency": True,
        "browserNative": True,
        "layerEditable": False,
        "licenseMetadata": False,
        "color": "≤256 索引色 + 1 透明索引",
        "animation": True,
        "projectStatus": "已实现：4 种流式模式 + 误差扩散开关",
        "bestFor": "兼容性最广的社交平台动图",
        "limit": "色彩受限；抖动可改善区域色偏但会增大体积",
    },
    {
        "format": "Lottie JSON",
        "standard": "Lottie JSON 规范 5.12.0（v/fr/ip/op/w/h/layers 必填）",
        "zeroDependency": False,
        "browserNative": False,
        "layerEditable": True,
        "licenseMetadata": False,
        "color": "矢量 + 内嵌位图",
        "animation": True,
        "projectStatus": "未实现（仅作格式对照评估）",
        "bestFor": "已有 Lottie 播放器生态的跨端动画",
        "limit": "需 lottie-web/播放器运行时；本项目坚持零依赖与 file:// 双击即用，故不采用",
    },
    {
        "format": ".moc3 / Live2D 工程",
        "standard": "Live2D Cubism 专有格式（含纹理 UV、蒙皮、参数化变形）",
        "zeroDependency": False,
        "browserNative": False,
        "layerEditable": True,
        "licenseMetadata": False,
        "color": "纹理贴图",
        "animation": True,
        "projectStatus": "未实现（差距清单第 2 项）",
        "bestFor": "专业 Live2D 工作流与商业运行时",
        "limit": "专有二进制、需 Cubism SDK 与授权；本项目明确不生成",
    },
]

SOURCES = [
    "W3C：PNG 规范第三版成为 W3C 推荐标准（2025-06），新增 APNG 与 HDR PNG",
    "W3C PNG 第三版 11.3.6：acTL/fcTL/fdAT 与帧矩形/offset、dispose_op、blend_op",
    "MDN：使用 SMIL 的 SVG 动画（Chrome 45 弃用 SMIL 的计划已中止）",
    "LottieFiles Docs：Lottie JSON Format Specification 5.12.0（必填字段与校验规则）",
    "Bunraku（arXiv:2607.27348）：单插画 → 有序 RGBA 图层 + 逐层三角网格 + 参数驱动顶点偏移",
    "Levin, Lischinski, Weiss (SIGGRAPH 2004)：Colorization using Optimization（涂鸦提示 + 二次代价）",
    "Parakkat, Memari, Cani：Delaunay Painting（区域邻接图、Color_Strength/Edge_Flow、小区域颜色扩散）",
    "LayerAvatar（arXiv:2501.04631）：分层 UV 特征平面与组件解耦（扩散模型路线，仅借鉴数据结构）",
]


def main():
    report = {
        "note": "开放格式与专有格式的对照结论；评估维度为本项目约束（零依赖、file:// 可用、"
                "可编辑、授权可追溯）。Lottie / .moc3 仅作对照，未实现。",
        "constraints": ["零神经网络", "零网络请求", "file:// 双击即用",
                        "绘制顺序与部件授权信息可追溯", "不生成专有二进制"],
        "rows": ROWS,
        "sources": SOURCES,
        "conclusion": "在既定约束下，分层 SVG 动画是唯一同时满足『零依赖 + 浏览器原生 + 逐层可编辑 + "
                      "授权元数据』的动画交付格式；APNG/GIF 面向成片分发，Lottie 需要播放器，"
                      ".moc3 属专有工程文件。",
    }
    p = ROOT / "eval" / "open_format_matrix.json"
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成 {p}（{len(ROWS)} 种格式 / {len(SOURCES)} 条资料）")


if __name__ == "__main__":
    main()
