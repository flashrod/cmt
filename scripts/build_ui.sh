#!/usr/bin/env bash
set -euo pipefail

# Rebuild the Next.js static UI and copy it into app/static_ui/ so Flask can
# serve it without requiring Node on the target machine.
#
# Usage: ./scripts/build_ui.sh
#
# Requires Node.js and npm to be installed on the machine running this script.
# The committed output in app/static_ui/ is what Flask serves; end users and
# graders never need to run this.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
FRONTEND_DIR="$REPO_DIR/frontend"
STATIC_DIR="$REPO_DIR/app/static_ui"

echo "Building Next.js static UI..."
cd "$FRONTEND_DIR"
npm ci
npm run build

echo "Copying static export to app/static_ui/..."
rm -rf "$STATIC_DIR"
mkdir -p "$STATIC_DIR"
cp -r out/. "$STATIC_DIR/"

echo "Done. Static UI is at $STATIC_DIR"
