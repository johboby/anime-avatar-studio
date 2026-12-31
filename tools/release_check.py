#!/usr/bin/env python3
"""一键落地验收：把散落在 README / 合规清单里的发布条件变成可执行的 go/no-go。

用法：
    python3 tools/release_check.py            # 完整验收（含单测与双运行时校验）
    python3 tools/release_check.py --quick    # 快速验收（静态检查 + 产物断言，不跑测试）

输出：控制台逐项 PASS/FAIL 总表 + `eval/release_check.json`。
退出码：0 = GO，1 = NO-GO（任一项 FAIL 即阻断）。

不引入新依赖、不联网；检查项全部可在干净克隆上复现。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

EVAL = ROOT / "eval"

REQUIRED_FILES = [
    "README.md", "requirements.txt", "cli.py",
    "compliance/asset_intake_checklist.md",
    "core/suggest.py", "core/mesh.py", "core/svg_anim.py", "core/viseme.py",
    "web/index.html", "web/app.js", "web/engine.js", "web/registry.js",
    "web/worker_bundle.js", "web/verify.js", "web/README.md",
    "tools/build_worker.py", "web/build_registry.py",
    "tools/eval_providers.py", "tools/eval_borda_sweep.py",
    "tools/eval_borda_voters.py", "tools/eval_autopilot.py",
    "tools/browser_bench.js", "tools/deploy_check.js", "tools/mobile_check.js",
    "tools/build_dist.py", "tools/fallback_check.js", "tools/share_check.js", "tools/variants_check.js", "tools/ci.sh",
    "core/variants.py",
    ".github/workflows/ci.yml",
    "dist/manifest.json", "dist/DEPLOY.md",
    "assets/registry.json",
]

# 静态安全扫描命中的外部调用模式（SVG 命名空间 http://www.w3.org 属数据字符串，白名单）
NET_PATTERNS = [
    (r"\bfetch\s*\(", "fetch()"),
    (r"\bXMLHttpRequest\b", "XMLHttpRequest"),
    (r"\bnew\s+WebSocket\s*\(", "WebSocket"),
    (r"\bnavigator\.sendBeacon\b", "sendBeacon"),
    (r"<script[^>]+src\s*=\s*[\"']https?://", "外部 script src"),
    (r"@import\s+url\(\s*[\"']?https?://", "外部 CSS @import"),
    (r"\bimport\s*\(\s*[\"']https?://", "动态 import 外链"),
]
ALLOWED_URL_LITERALS = ("http://www.w3.org/2000/svg", "http://www.w3.org/1999/xlink")


def add(checks, name, ok, detail=""):
    checks.append({"name": name, "ok": bool(ok), "detail": str(detail)})
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" · {detail}" if detail else ""))
    return ok


def load(name):
    p = EVAL / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def static_checks(checks):
    missing = [f for f in REQUIRED_FILES if not (ROOT / f).exists()]
    add(checks, "必需文件清单", not missing,
        f"{len(REQUIRED_FILES)} 项" if not missing else "缺: " + ", ".join(missing))
    # 依赖可导入
    try:
        import PIL  # noqa: F401
        import numpy  # noqa: F401
        add(checks, "运行依赖 Pillow / numpy", True)
    except ImportError as e:
        add(checks, "运行依赖 Pillow / numpy", False, str(e))
    # 零外部请求静态扫描
    hits = []
    for p in sorted((ROOT / "web").glob("*")):
        if p.suffix not in (".js", ".html", ".json") or p.name == "worker_bundle.js":
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        for pat, label in NET_PATTERNS:
            for m in re.finditer(pat, txt, re.I):
                hits.append(f"{p.name}:{label}")
        for m in re.finditer(r"https?://[^\s\"'<>)]+", txt):
            u = m.group(0)
            if not any(u.startswith(a) for a in ALLOWED_URL_LITERALS):
                hits.append(f"{p.name}:外链 {u[:70]}")
    add(checks, "前端零网络调用静态扫描", not hits,
        "仅 SVG 命名空间字面量" if not hits else "; ".join(hits[:6]))
    # 源码不得硬编码模型推理入口（保持非大模型约束）
    banned = []
    for p in list((ROOT / "core").glob("*.py")) + list((ROOT / "web").glob("*.js")):
        t = p.read_text(encoding="utf-8", errors="replace")
        for kw in ("onnxruntime", "torch.", "tensorflow", "openai."):
            if kw in t:
                banned.append(f"{p.name}:{kw}")
    add(checks, "零神经网络 / 零云端推理", not banned,
        "" if not banned else "; ".join(banned[:6]))


def artifact_checks(checks):
    fp = load("structure_py.json")
    ok = bool(fp and fp.get("cases"))
    if ok:
        shapes = sum(len(c.get("layers", [])) for c in fp["cases"])
        # 指纹结构：43 图层 / 144 图元由 verify.js 断言，这里只确认用例数与建议位指纹
        ok = len(fp["cases"]) == 5 and "suggestionCase" in fp
    add(checks, "结构指纹可用性", ok,
        f"{len(fp['cases']) if fp else 0} 用例" if fp else "缺 structure_py.json")
    pe = load("provider_eval.json")
    add(checks, "provider 评测 27 组", bool(pe and len(pe.get("rows", [])) == 27
                                          and pe.get("borda", {}).get("scoreAndColorConsistent")))
    bs = load("borda_sweep.json")
    add(checks, "权重扫描 33 组 / 单调性", bool(bs and len(bs.get("rows", [])) == 33
                                            and all(bs.get("monotoneUnfilled", {}).values())))
    bv = load("borda_voters_eval.json")
    add(checks, "三 voter 研究结论", bool(bv and bv.get("cases") == 18
                                       and not any(bv.get("strictlyBetterThanTwoCount", {}).values())))
    ap = load("autopilot_eval.json")
    add(checks, "多步模拟 21 条 / 默认档决策", bool(
        ap and len(ap.get("runs", [])) == 21
        and ap.get("adaptiveWinsOverBestFixed") == 0
        and ap.get("productDecision", {}).get("addAutopilotToProduction") is False
        and ap.get("coverageVsDefault", {}).get("inheritanceNotWorseInAllSeeds")))
    bb = load("browser_bench.json")
    add(checks, "真实浏览器 3 轮 / 21 次导出", bool(
        bb and bb.get("cyclesRun") == 3
        and bb.get("stability", {}).get("totalExports") == 21
        and bb.get("stability", {}).get("allSucceeded")
        and bb.get("zeroExternalRequests")
        and bb.get("workerEnabled")
        and bb.get("stability", {}).get("noConfidentMemoryGrowth")))
    dc = load("deploy_check.json")
    add(checks, "静态站点部署实测（dist/ 发布目录）", bool(
        dc and dc.get("zeroExternalRequests") and dc.get("workerEnabled")
        and dc.get("exports", {}).get("allSucceeded")
        and dc.get("url", "").endswith("/dist/index.html")
        and dc.get("webVsDist", {}).get("identical")
        and dc.get("deployment", {}).get("releaseDirectory", "").startswith("dist/")),
        f"{len(dc.get('exports', {}).get('scenarios', []))} 场景 / dist 实测" if dc else "缺 deploy_check.json")
    fc = load("fallback_check.json")
    add(checks, "Worker 降级路径实测 GO", bool(
        fc and fc.get("decision") == "GO" and fc.get("workerDisabled")
        and fc.get("zeroExternalRequests") and not fc.get("pageErrors")
        and fc.get("exports") and all(
            e.get("ok") and e.get("downgradedTo512")
            and e.get("messageHasDowngradeTag") and e.get("noStreamClaim")
            for e in fc["exports"])
        and fc.get("paint", {}).get("stroke") and fc.get("paint", {}).get("localSuggestion")),
        f"{len(fc.get('exports', []))} 降级导出 / 512px 回退" if fc else "缺 fallback_check.json")
    sc = load("share_check.json")
    add(checks, "角色复用闭环实测 GO", bool(
        sc and sc.get("decision") == "GO"
        and sc.get("zeroExternalRequests") and sc.get("workerEnabled")
        and not sc.get("pageErrors")
        and sc.get("importFlow", {}).get("exported")
        and sc.get("importFlow", {}).get("restored")
        and sc.get("shareFlow", {}).get("generated")
        and sc.get("shareFlow", {}).get("restored")
        and sc.get("badHash", {}).get("rejected")
        and sc.get("rejectFlow", {}).get("rejected")
        and sc.get("fileFlow", {}).get("restored")),
        f"导入/分享/负例/file:// 全通过 · hash {sc.get('shareFlow', {}).get('hashBytes') if sc else 'n/a'} B")
    vk = load("variants_check.json")
    ve = load("variants_eval.json")
    vd = load("variants_distance.json")
    add(checks, "变体探索实测 GO", bool(
        vk and vk.get("decision") == "GO"
        and vk.get("zeroExternalRequests") and vk.get("workerEnabled")
        and not vk.get("pageErrors")
        and vk.get("crossRuntime", {}).get("seedsMatch")
        and vk.get("crossRuntime", {}).get("metaMatch")
        and vk.get("adopt", {}).get("correct") and vk.get("adopt", {}).get("staleTagged")
        and vk.get("sheet", {}).get("ok") and vk.get("mobile", {}).get("correct")
        and ve and ve.get("validationErrors") == 0
        and ve.get("uniqueCombos") == ve.get("n")
        and vd and vd.get("pairCount") == 28),
        f"{ve.get('n') if ve else 'n/a'} 候选 / 组合多样性 {ve.get('comboDiversity') if ve else 'n/a'}"
        f" · dHash 均值 {vd.get('variantMean') if vd else 'n/a'}")
    # CI 配置必须与闸门命令一致
    ci = ROOT / ".github" / "workflows" / "ci.yml"
    sh = ROOT / "tools" / "ci.sh"
    ci_ok = (ci.exists() and sh.exists()
             and "python cli.py release" in ci.read_text(encoding="utf-8")
             and "tools/ci.sh" in ci.read_text(encoding="utf-8")
             and "python cli.py release" in sh.read_text(encoding="utf-8"))
    add(checks, "CI 配置存在且调用发布闸门", ci_ok)
    # 产品默认档与引擎默认权重分离
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    py = (ROOT / "core" / "suggest.py").read_text(encoding="utf-8")
    js = (ROOT / "web" / "engine.js").read_text(encoding="utf-8")
    add(checks, "默认档分离（UI 0.8 / 引擎 0.5）",
        '<option value="0.8" selected>' in html
        and 'BORDA_WEIGHTS = {"rule": 0.5, "diffusion": 0.5}' in py
        and "const BORDA_WEIGHTS = {rule: .5, diffusion: .5};" in js)
    # 许可 BOM 发布阻断项：用生产口径 usage_summary 断言「商用可发布」与「非商用被拦下」
    try:
        from core import packs, registry as regmod
        base = regmod.load_registry()
        s_base = packs.usage_summary(base)
        ext = regmod.load_registry(str(ROOT / "assets" / "registry_extended.json"))
        s_ext = packs.usage_summary(ext)
        ok = (not s_base["blockers"]
              and "pack_outfit_atelier" in s_ext["nonCommercialPacks"]
              and any("pack_outfit_atelier" in b for b in s_ext["blockers"]))
        add(checks, "许可 BOM 发布阻断项可识别", ok,
            f"基础库 {s_base['packCount']} 包 / 无阻断；扩展库识别 {len(s_ext['blockers'])} 个非商用阻断")
    except Exception as e:
        add(checks, "许可 BOM 非商用阻断项可识别", False, str(e))
    # 静态发布目录：从 index.html 解析 script src 自动收集，避免手写清单漏项
    try:
        m = json.loads((ROOT / "dist" / "manifest.json").read_text(encoding="utf-8"))
        names = [e["name"] for e in m["files"]]
        ok = (m["fileCount"] == 7 and m["totalBytes"] < 1024 * 1024
              and "index.html" in names and "worker_bundle.js" in names
              and "registry_extended.js" in names and "packs.js" in names
              and all((ROOT / "dist" / n).exists() for n in names))
        add(checks, "静态交付物完整且轻量", ok,
            f"dist/ {m['fileCount']} 文件 / {m['totalBytes'] / 1024:.1f} KB · 哈希 {m['versionHash']}")
    except Exception as e:
        add(checks, "静态交付物完整且轻量", False, str(e))
    r = subprocess.run([sys.executable, "tools/build_dist.py", "--check"],
                       cwd=ROOT, capture_output=True, text=True, timeout=120)
    add(checks, "发布目录与源码逐字节一致", r.returncode == 0,
        (r.stdout.strip() or r.stderr.strip())[:160])
    mc = load("mobile_check.json")
    add(checks, "手机竖屏实测 GO", bool(
        mc and mc.get("decision") == "GO"
        and mc.get("layout", {}).get("noHorizontalOverflow")
        and mc.get("layout", {}).get("canvasSquare")
        and mc.get("workerEnabled") and mc.get("zeroExternalRequests")
        and mc.get("draft", {}).get("restoreOk") and mc.get("draft", {}).get("clearOk")
        and mc.get("paint", {}).get("stroke") and mc.get("export", {}).get("ok")),
        f"390×844 · 存档/上色/导出 {mc.get('decision') if mc else 'n/a'}")


def run(checks, name, cmd, timeout=300):
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                           timeout=timeout)
        tail = (r.stdout + r.stderr).strip().splitlines()
        detail = next((l.strip() for l in reversed(tail)
                       if "OK" in l or "Ran " in l or "FAIL" in l or "差异" in l), "")
        return add(checks, name, r.returncode == 0, detail[:160])
    except Exception as e:
        return add(checks, name, False, str(e))


def main():
    ap = argparse.ArgumentParser(description="一键落地验收 go/no-go")
    ap.add_argument("--quick", action="store_true", help="跳过单测与双运行时校验")
    args = ap.parse_args()
    checks = []
    print("=== 静态与依赖 ===")
    static_checks(checks)
    print("=== 产物与决策 ===")
    artifact_checks(checks)
    if not args.quick:
        print("=== 执行链 ===")
        run(checks, "资产/Worker 构建链", [sys.executable, "web/build_registry.py"], 120)
        run(checks, "Worker bundle 构建", [sys.executable, "tools/build_worker.py"], 120)
        run(checks, "单元测试", [sys.executable, "-m", "unittest", "discover", "-s", "tests"], 300)
        run(checks, "双运行时一致性校验", ["node", "web/verify.js"], 300)
        run(checks, "CLI 冒烟", [sys.executable, "cli.py", "generate", "--seed", "7"], 120)
    go = all(c["ok"] for c in checks)
    report = {
        "note": "一键落地验收：把 README / 合规清单的发布条件变成可执行 go/no-go。"
                "全链不联网、不调用大模型；`--quick` 跳过单测与双运行时校验。",
        "mode": "quick" if args.quick else "full",
        "checks": checks, "total": len(checks),
        "passed": sum(1 for c in checks if c["ok"]),
        "failed": [c["name"] for c in checks if not c["ok"]],
        "decision": "GO" if go else "NO-GO",
        "releaseGates": [
            "零外部网络调用（静态扫描 + 真实浏览器实测双重验证）",
            "零神经网络 / 零云端推理",
            "双运行时一致性差异 0 处",
            "全部评测产物可复查且结论未被篡改",
            "许可 BOM 非商用阻断项可识别",
        ],
    }
    p = EVAL / "release_check.json"
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n=== {report['decision']} === {report['passed']}/{report['total']} 项通过")
    if not go:
        print("阻断项: " + ", ".join(report["failed"]))
    print(f"已生成 {p}")
    return 0 if go else 1


if __name__ == "__main__":
    raise SystemExit(main())
