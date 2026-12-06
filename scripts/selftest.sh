#!/usr/bin/env bash
# 交付前自测：Python 引擎/API 测试 + 前端几何 Node 测试。
# 用法：bash scripts/selftest.sh [python解释器]
set -euo pipefail
PY="${1:-python3}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "== Python 测试（引擎 + Flask API 状态机） =="
"$PY" -m pytest tests/

echo "== Node 几何公式一致性测试 =="
node --test tests/geo.test.js

echo "== 全部自测通过 =="
echo "如需对运行中的服务做 HTTP 端到端冒烟："
echo "  python scripts/smoke_http.py http://127.0.0.1:8000"
echo "  node scripts/dom_smoke.js http://127.0.0.1:8000  # 需先 cd scripts && npm i jsdom"
