#!/usr/bin/env bash
# Replace the data of this platform by a backup: this machine's own, or that of another machine.
# See `task restore` and docs/operations.md; the options are those of restore.py.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KUBECTL="${KUBECTL:-kubectl}"
check="" arguments=()
while (($#)); do
  case "$1" in
    --from | --password-file) arguments+=("$1" "$(realpath -e -- "${2:?$1 needs a path}")"); shift 2 ;;
    --check) check=yes; arguments+=("$1"); shift ;;
    *) arguments+=("$1"); shift ;;
  esac
done
sudo test -f /etc/platform-backup/config.json || { echo "The platform is not installed here. Run: ./up" >&2; exit 1; }
"$KUBECTL" get --raw /readyz >/dev/null || { echo "The platform does not run. Run: task start" >&2; exit 1; }

# Its alerts would only report what happens here. The start below turns them on again.
if [[ -z "$check" ]]; then sudo systemctl stop platform-alerts.timer 2>/dev/null || true; fi
result=0
sudo KUBECTL="$(command -v "$KUBECTL")" KUBECONFIG="$KUBECONFIG" python3 -I "$ROOT/scripts/restore.py" "${arguments[@]}" || result=$?
if [[ -n "$check" ]] || ((result)); then
  if [[ -z "$check" ]] && systemctl cat platform-alerts.timer >/dev/null 2>&1; then sudo systemctl start platform-alerts.timer; fi
  exit "$result"
fi
KUBECTL="$KUBECTL" bash "$ROOT/scripts/platform.sh" start
cd "$ROOT"
task backup
task verify
