#!/usr/bin/env bash
# ══════════════════════════════════════════════════════════════════
# DTWO — Local dev environment setup
# Usage: bash scripts/setup_dev_env.sh
#
# Generates .env.local from .env.local.example with absolute paths
# resolved from your checked-out repository location.
# ══════════════════════════════════════════════════════════════════
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CODEBASE_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PROJECT_DIR="$(cd "${CODEBASE_DIR}/.." && pwd)"
DATASETS_DIR="${PROJECT_DIR}/datasets"

ENV_LOCAL="${CODEBASE_DIR}/.env.local"
ENV_EXAMPLE="${CODEBASE_DIR}/.env.local.example"

if [[ ! -f "${ENV_EXAMPLE}" ]]; then
  echo "ERROR: ${ENV_EXAMPLE} not found — cannot generate .env.local"
  exit 1
fi

echo "Generating ${ENV_LOCAL} ..."

sed \
  -e "s|/path/to/project/datasets/footwear_warehouse|${DATASETS_DIR}/footwear_warehouse|g" \
  -e "s|/path/to/project/datasets/MixedPalletBoxes|${DATASETS_DIR}/MixedPalletBoxes|g" \
  "${ENV_EXAMPLE}" > "${ENV_LOCAL}"

# Ensure ENVIRONMENT=local is present
if ! grep -q "^ENVIRONMENT=local" "${ENV_LOCAL}"; then
  sed -i "1s/^/ENVIRONMENT=local\n/" "${ENV_LOCAL}"
fi

echo "Done. Review ${ENV_LOCAL} before running make dev."
echo ""
echo "  FOOTWEAR_DATA_PATH  = ${DATASETS_DIR}/footwear_warehouse"
echo "  MIXEDPALLET_DATA_PATH = ${DATASETS_DIR}/MixedPalletBoxes"
