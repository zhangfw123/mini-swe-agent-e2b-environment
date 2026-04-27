#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

: "${OPENAI_API_KEY:?Set OPENAI_API_KEY before running this script}"
: "${E2B_API_KEY:?Set E2B_API_KEY before running this script}"

run_dir="runs/swebench_pro_e2b_qwen36plus_all"
mkdir -p "$run_dir"

env \
  OPENAI_API_KEY="$OPENAI_API_KEY" \
  E2B_API_KEY="$E2B_API_KEY" \
  .venv/bin/mini-extra swebench \
  --subset pro \
  --split test \
  --workers 2 \
  -o "$run_dir" \
  -c src/minisweagent/config/benchmarks/swebench.yaml \
  -c src/minisweagent/config/benchmarks/swebench_e2b_auto.yaml \
  > "$run_dir/launch.log"

echo "$run_dir"
