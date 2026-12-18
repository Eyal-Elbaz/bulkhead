#!/usr/bin/env bash
# Build a self-contained stdlib zipapp: dist/bulkhead.pyz
# The pyz bundles the bulkhead/ package; Python 3.10+ is required (X | None hints).
set -euo pipefail

cd "$(dirname "$0")/.."

STAGE="dist/pyzstage"
OUT="dist/bulkhead.pyz"

rm -rf "$STAGE" dist/bulkhead.pyz
mkdir -p "$STAGE" dist

# Copy only the runtime package; drop caches and tests.
cp -r bulkhead "$STAGE/bulkhead"
find "$STAGE" -name '__pycache__' -type d -prune -exec rm -rf {} +

# zipapp -m generates the root __main__.py entry point.
python3 -m zipapp "$STAGE" \
  -o "$OUT" \
  -p '/usr/bin/env python3' \
  -m bulkhead.cli:main

rm -rf "$STAGE"
chmod +x "$OUT"

echo "built $OUT"
ls -lh "$OUT"
