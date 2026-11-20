#!/usr/bin/env bash
# Assemble the Hugging Face Space repository from this project.
# Usage: app/build_space.sh <path-to-cloned-space-repo>
set -euo pipefail
DEST="${1:?usage: app/build_space.sh <path-to-cloned-space-repo>}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$DEST/app" "$DEST/src" "$DEST/data/published" "$DEST/data/reports"
cp "$ROOT/app/Dockerfile" "$ROOT/app/requirements.txt" "$DEST/"
cp "$ROOT/app/space_README.md" "$DEST/README.md"
cp "$ROOT/app/app.py" "$DEST/app/"
cp "$ROOT/pyproject.toml" "$DEST/"
rm -rf "$DEST/src/crashcommute"
cp -r "$ROOT/src/crashcommute" "$DEST/src/"
find "$DEST/src" -name "__pycache__" -type d -prune -exec rm -rf {} +
# All published files keep the manifest checks consistent (~50 MB; Parquet via git LFS).
cp "$ROOT"/data/published/* "$DEST/data/published/"
cp "$ROOT/data/reports/phase2a_manifest.json" "$DEST/data/reports/" 2>/dev/null || true
cat > "$DEST/.gitattributes" <<'ATTR'
*.parquet filter=lfs diff=lfs merge=lfs -text
data/published/preset_commutes.json filter=lfs diff=lfs merge=lfs -text
ATTR
echo "Space files written to $DEST:"
du -sh "$DEST"/data/published
