#!/usr/bin/env bash
set -euo pipefail

BUNDLE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${BUNDLE_ROOT}"

python - <<'PY'
import importlib

modules = [
    "minisweagent",
    "datasets",
    "litellm",
    "e2b",
]

for name in modules:
    importlib.import_module(name)
    print(f"OK import {name}")
PY

mini-extra --help >/dev/null
mini-extra swebench --help >/dev/null
mini-extra swebench-prebuild-e2b --help >/dev/null

echo "mini-extra commands OK"
echo "Environment verification finished successfully."
