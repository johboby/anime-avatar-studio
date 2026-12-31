#!/usr/bin/env python3
"""从 assets/registry*.json 生成 web/registry*.js（唯一事实来源内联）。

把资产契约内联成 JS，使 index.html 可直接以 file:// 打开，
无需 fetch、无需本地服务器、无 CORS 与网络请求。
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent


def emit(src: Path, dst: Path, var: str):
    reg = json.loads(src.read_text(encoding="utf-8"))
    reg.pop("_path", None)
    payload = json.dumps(reg, ensure_ascii=False, separators=(",", ":"))
    dst.write_text(
        "/* 自动生成，勿手改。来源 " + src.relative_to(ROOT).as_posix() + " */\n"
        "(function (root) { root." + var + " = " + payload + "; })"
        "(typeof globalThis !== 'undefined' ? globalThis : this);\n",
        encoding="utf-8",
    )
    print(f"已生成 {dst}（{dst.stat().st_size} 字节，{len(reg['parts'])} 个槽位，"
          f"{sum(len(v) for v in reg['parts'].values())} 个部件）")


def emit_packs():
    src = ROOT / "assets" / "packs"
    if not src.exists():
        return
    raw = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(src.glob("*.json"))]
    (WEB / "packs.js").write_text(
        "/* 自动生成，勿手改。来源 assets/packs/*.json（原始包，供运行时合并） */\n"
        "(function (root) { root.AAS_PACKS = "
        + json.dumps(raw, ensure_ascii=False, separators=(",", ":")) + "; })"
        "(typeof globalThis !== 'undefined' ? globalThis : this);\n",
        encoding="utf-8")
    print(f"已生成 {WEB / 'packs.js'}（{len(raw)} 个原始包）")


def main():
    emit(ROOT / "assets" / "registry.json", WEB / "registry.js", "AAS_REGISTRY")
    ext = ROOT / "assets" / "registry_extended.json"
    if ext.exists():
        emit(ext, WEB / "registry_extended.js", "AAS_REGISTRY_EXT")
    emit_packs()


if __name__ == "__main__":
    main()
