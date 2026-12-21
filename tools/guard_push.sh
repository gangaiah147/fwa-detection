#!/usr/bin/env bash
# Spec 007 (FR-725): run the Claude Code push guard with the first working Python.
# Candidates must run `-c ''`, which skips the Windows Store "python" stub.
# With no Python, block only input that mentions git+push or gh+merge, and allow everything else.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
input="$(cat)"
for py in "$root/.venv/Scripts/python.exe" "$root/.venv/bin/python" python3 python; do
  if "$py" -c '' >/dev/null 2>&1; then
    printf '%s' "$input" | "$py" "$root/tools/guard_push.py"
    exit $?
  fi
done
if printf '%s' "$input" | grep -qiE 'git.*push|gh.*merge'; then
  echo "guard_push: no working Python found, so push and merge commands are blocked. Install Python 3.11+." >&2
  exit 2
fi
exit 0
