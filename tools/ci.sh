#!/usr/bin/env bash
# 通用 CI 入口：任何能跑 bash + Python + Node 的流水线都可调用。
# 与 .github/workflows/ci.yml 调用同一套命令；发布判据只有 `python cli.py release`。
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== 1/8 依赖 =="
python3 -m pip install --quiet -r requirements.txt
python3 -c "import PIL, numpy; print('Pillow/numpy OK')"
node --version

echo "== 2/8 构建链 =="
python3 web/build_registry.py
python3 tools/build_worker.py
python3 -c "import sys;sys.path.insert(0,'.');from eval.structure_fingerprint import main;main()"

echo "== 3/8 评测产物再生 =="
python3 tools/eval_providers.py
python3 tools/eval_borda_sweep.py
python3 tools/eval_borda_voters.py
python3 tools/eval_autopilot.py
python3 tools/eval_delta_dither.py
python3 tools/open_format_matrix.py
python3 tools/compare_large_benches.py
python cli.py variants --seed 4242 --n 8

echo "== 4/8 发布目录 =="
python3 tools/build_dist.py
python3 tools/build_dist.py --check

echo "== 5/8 双运行时一致性 =="
node web/verify.js

echo "== 6/8 单元测试 =="
python3 -m unittest discover -s tests

echo "== 7/8 真实浏览器实测（需 Playwright + Chromium）=="
if [ "${SKIP_BROWSER_TESTS:-0}" = "1" ]; then
  echo "SKIP_BROWSER_TESTS=1：跳过（产物 json 沿用仓库版本）"
else
  node tools/browser_bench.js --cycles 3
  node tools/deploy_check.js
  node tools/mobile_check.js
  node tools/fallback_check.js
  node tools/share_check.js
  node tools/variants_check.js
fi

echo "== 8/8 发布闸门 =="
python cli.py release
