#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST_DIR="${REPO_ROOT}/dist"
BUNDLE_NAME="${1:-mini-swe-agent-linux-vllm-bundle}"
STAGE_DIR="${DIST_DIR}/${BUNDLE_NAME}"
ARCHIVE_PATH="${DIST_DIR}/${BUNDLE_NAME}.tar.gz"

mkdir -p "${DIST_DIR}"
rm -rf "${STAGE_DIR}"
mkdir -p "${STAGE_DIR}" "${STAGE_DIR}/src"

cp "${REPO_ROOT}/README.md" "${STAGE_DIR}/README.md"
cp "${REPO_ROOT}/LICENSE.md" "${STAGE_DIR}/LICENSE.md"
cp "${REPO_ROOT}/pyproject.toml" "${STAGE_DIR}/pyproject.toml"
cp "${REPO_ROOT}/uv.lock" "${STAGE_DIR}/uv.lock"
cp -R "${REPO_ROOT}/src/minisweagent" "${STAGE_DIR}/src/"
cp -R "${REPO_ROOT}/server_bundle" "${STAGE_DIR}/"

find "${STAGE_DIR}" -type d -name "__pycache__" -prune -exec rm -rf {} +
find "${STAGE_DIR}" -type f \( -name "*.pyc" -o -name "*.pyo" -o -name ".DS_Store" \) -delete

rm -f "${STAGE_DIR}/src/minisweagent/config/benchmarks/swebench_e2b.yaml"
rm -f "${STAGE_DIR}/src/minisweagent/config/benchmarks/swebench_e2b_auto.yaml"
rm -f "${STAGE_DIR}/src/minisweagent/config/benchmarks/swebench_e2b_full.yaml"

python3 - "${STAGE_DIR}" "${ARCHIVE_PATH##*/}" <<'PY'
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

stage_dir = Path(sys.argv[1])
archive_name = sys.argv[2]

manifest = {
    "bundle_name": stage_dir.name,
    "archive_name": archive_name,
    "created_at_utc": datetime.now(timezone.utc).isoformat(),
    "source_platform": platform.platform(),
    "source_machine": platform.machine(),
    "python_version": platform.python_version(),
}

(stage_dir / "bundle_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
PY

rm -f "${ARCHIVE_PATH}"
tar -czf "${ARCHIVE_PATH}" -C "${DIST_DIR}" "${BUNDLE_NAME}"

echo "Wrote ${ARCHIVE_PATH}"
echo "Bundle instructions: ${STAGE_DIR}/server_bundle/README.md"
