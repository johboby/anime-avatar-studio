#!/usr/bin/env python3
"""生成可直接上传的静态发布目录 `dist/`。

从 `web/index.html` 解析 `<script src="...">`，自动收集全部运行时依赖，
避免手写清单漏项（v0.17 的"5 个运行时文件"口径即因此偏小）。

产物：
  dist/            仅 index.html + 本地 script（无测试、无评测工具、无 Python）
  dist/manifest.json  文件清单：字节数 + SHA256 + 版本哈希 + 部署说明
  dist/DEPLOY.md      三步上线说明

设计约束：零构建、零转译、零压缩改写——逐字节复制，产物与源完全一致；
`--check` 只校验不写盘，供发布闸门与 CI 使用。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DIST = ROOT / "dist"
MANIFEST = "manifest.json"


def script_srcs(html: str) -> list[str]:
    srcs = re.findall(r'<script[^>]+src\s*=\s*["\']([^"\']+)["\']', html, re.I)
    for s in srcs:
        if re.match(r"^(https?:)?//", s, re.I) or s.startswith("data:"):
            raise SystemExit(f"index.html 存在外部/内联 script src：{s}")
        if "/" in s or "\\" in s:
            raise SystemExit(f"script src 必须是同目录相对文件名：{s}")
    return srcs


def runtime_files() -> list[Path]:
    html = (WEB / "index.html").read_text(encoding="utf-8")
    return [WEB / "index.html"] + [WEB / s for s in script_srcs(html)]


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def manifest(files: list[Path]) -> dict:
    entries = [{"name": p.name, "bytes": p.stat().st_size, "sha256": digest(p)}
               for p in files]
    v = hashlib.sha256("".join(e["sha256"] for e in entries).encode()).hexdigest()[:16]
    return {
        "product": "anime-avatar-studio", "versionHash": v,
        "note": "静态发布目录清单；逐字节复制自 web/，无构建/转译/压缩改写。"
                "index.html 的 script src 全部本地相对路径，Blob Worker 已内联。",
        "files": entries, "fileCount": len(entries),
        "totalBytes": sum(e["bytes"] for e in entries),
        "deployment": {
            "requirement": "任意静态文件托管（nginx / 对象存储 / CDN / Pages）或本地 file://",
            "serverSideLogic": False, "buildStep": False,
            "runtimeDependencies": "无（Canvas 2D + 原生 JS + Blob Worker）",
            "pythonDependencies": "前端运行不需要；仅离线 CLI / 评测工具需 Pillow + numpy",
            "upload": "上传 dist/ 内全部文件到站点根目录或任意子目录，保持相对路径",
            "entry": "index.html",
        },
        "boundaries": ["不生成 .psd / .moc3 专有二进制",
                       "导出物：PNG / 分层 SVG / GIF / APNG / 角色 JSON / 许可 BOM",
                       "零网络请求、零神经网络、零云端推理"],
    }


DEPLOY_MD = """# 静态站点部署说明

`dist/` 是**可直接上传**的发布目录，由 `python3 tools/build_dist.py` 从 `web/` 逐字节复制生成。

## 三步上线

1. 上传 `dist/` 内全部文件到静态托管（nginx / 对象存储 / CDN / Pages），保持相对路径；入口 `index.html`。
2. 浏览器访问对应 URL；或本地 `python3 -m http.server` 后访问 `index.html`。
3. 发布前在源码目录跑 `python cli.py release`，`GO` 才发版。

## 前提与边界

- 无构建步骤、无服务端逻辑、无运行时依赖；`worker_bundle.js` 已内联 Worker 代码，无需 fetch。
- 前端不依赖 Python；Pillow + numpy 只用于离线 CLI 与评测工具。
- 产物字节与 `web/` 源文件一致，可用 `manifest.json` 的 SHA256 逐项复核。
- 零网络请求、零神经网络、零云端推理；不生成 `.psd` / `.moc3`。

## 验收

- `node tools/deploy_check.js`（静态 http 托管实测）
- `node tools/mobile_check.js`（手机竖屏实测）
- `node web/verify.js`（双运行时一致性）
- `python cli.py release`（一键发布闸门）
"""


def check() -> tuple[bool, str]:
    files = runtime_files()
    m = manifest(files)
    if not DIST.exists():
        return False, "dist/ 不存在，请先运行 python3 tools/build_dist.py"
    got = json.loads((DIST / MANIFEST).read_text(encoding="utf-8"))
    if got != m:
        return False, "dist/manifest.json 与 web/ 当前文件不一致（需重新生成）"
    for p in files:
        q = DIST / p.name
        if not q.exists() or q.read_bytes() != p.read_bytes():
            return False, f"dist/{p.name} 与源文件不一致"
    extra = {x.name for x in DIST.iterdir() if x.is_file()} - {
        *(p.name for p in files), MANIFEST, "DEPLOY.md"}
    if extra:
        return False, "dist/ 含非运行时文件: " + ", ".join(sorted(extra))
    return True, f"{len(files)} 个运行时文件 / {m['totalBytes']:,} B 一致，版本哈希 {m['versionHash']}"


def main():
    ap = argparse.ArgumentParser(description="生成/校验静态发布目录 dist/")
    ap.add_argument("--check", action="store_true", help="只校验不写盘")
    args = ap.parse_args()
    files = runtime_files()
    for p in files:
        if not p.exists():
            raise SystemExit(f"缺少运行时文件 {p}")
    if args.check:
        ok, msg = check()
        print(("PASS  " if ok else "FAIL  ") + msg)
        return 0 if ok else 1
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir()
    for p in files:
        # 沙盒/某些托管环境不允许 copystat；逐字节复制即可满足"产物与源一致"
        shutil.copyfile(p, DIST / p.name)
    m = manifest(files)
    (DIST / MANIFEST).write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    (DIST / "DEPLOY.md").write_text(DEPLOY_MD, encoding="utf-8")
    print(f"已生成 {DIST}（{m['fileCount']} 个运行时文件 / {m['totalBytes']:,} B，"
          f"版本哈希 {m['versionHash']}）")
    print("  " + " / ".join(e["name"] for e in m["files"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
