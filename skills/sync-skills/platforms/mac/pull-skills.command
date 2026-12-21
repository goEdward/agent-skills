#!/usr/bin/env bash
set -euo pipefail

# Automatically resolve repository root from this script's location
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_DIR="${SKILLS_REPO_DIR:-$(cd "$SCRIPT_DIR/../../../.." && pwd -P)}"

REPO_DIR="$(cd "$REPO_DIR" && pwd -P)" || { echo "Check SKILLS_REPO_DIR." >&2; exit 1; }
entry="$REPO_DIR/skills/sync-skills/scripts/sync_tool.py"
if [[ "$(git -C "$REPO_DIR" rev-parse --show-toplevel 2>/dev/null)" != "$REPO_DIR" ||
      ! -f "$entry" || ! -f "$REPO_DIR/setup.py" || ! -f "$REPO_DIR/bootstrap.sh" ]]; then
  echo "Expected an agent-skills Git worktree. Check SKILLS_REPO_DIR." >&2
  exit 1
fi
python_exe="$(sh "$REPO_DIR/bootstrap.sh")" || exit 1
"$python_exe" -I -B -c 'import sys; sys.exit(sys.version_info < (3, 10))' || {
  echo "Python 3.10+ required before pulling." >&2
  exit 1
}
echo "==> Pulling latest skills in: $REPO_DIR"
if "$python_exe" -B -X utf8 "$entry" --repo "$REPO_DIR" pull --refresh-setup; then
  echo "==> Done."
else
  rc=$?
  echo "Check Git status. If pull succeeded but mounts failed, fix the error and retry:" >&2
  printf '  %q %q --refresh-installed\n' "$python_exe" "$REPO_DIR/setup.py" >&2
  exit "$rc"
fi
