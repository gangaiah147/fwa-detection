#!/usr/bin/env bash
# Spec 007 (FR-715): point git at the repo's hooks (.githooks/pre-push). Run once per clone.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
git config core.hooksPath .githooks
chmod +x .githooks/pre-push tools/guard_push.sh 2>/dev/null || true
found=""
for py in .venv/Scripts/python.exe .venv/bin/python python3 python; do
  if "$py" -c '' >/dev/null 2>&1; then found="$py"; break; fi
done
if [ -z "$found" ]; then
  echo "WARNING: no working Python found (tried .venv, python3, python). Pushes will be stopped until you install Python 3.11+." >&2
else
  echo "Hooks will use: $found"
fi
echo "core.hooksPath set to .githooks. Pushes now run the pre-push review (skip once with git push --no-verify)."
