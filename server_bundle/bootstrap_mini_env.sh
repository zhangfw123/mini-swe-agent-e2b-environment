#!/usr/bin/env bash
set -euo pipefail

ENV_NAME="${1:-mini-swe-agent}"
BUNDLE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if ! command -v conda >/dev/null 2>&1; then
  echo "conda not found in PATH" >&2
  exit 1
fi

eval "$(conda shell.bash hook)"

if conda env list | awk '{print $1}' | grep -Fxq "${ENV_NAME}"; then
  conda env update -n "${ENV_NAME}" -f "${BUNDLE_ROOT}/server_bundle/environment.linux.yml" --prune
else
  conda env create -n "${ENV_NAME}" -f "${BUNDLE_ROOT}/server_bundle/environment.linux.yml"
fi

conda activate "${ENV_NAME}"
cd "${BUNDLE_ROOT}"

uv sync --active --frozen --extra e2b --no-dev

echo
echo "Environment ready."
echo "Activate it with: conda activate ${ENV_NAME}"
