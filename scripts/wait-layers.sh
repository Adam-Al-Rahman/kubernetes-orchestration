#!/usr/bin/env bash
# Wait until Flux applied the newest commit of the repository to these layers.
#   wait-layers.sh NAME...
set -euo pipefail
KUBECTL="${KUBECTL:-kubectl}"
for name in "$@"; do
  end=$((SECONDS + 1800))
  while :; do
    wanted="$("$KUBECTL" -n flux-system get gitrepository flux-system -o jsonpath='{.status.artifact.revision}' 2>/dev/null || true)"
    state="$("$KUBECTL" -n flux-system get kustomization "$name" -o json 2>/dev/null |
      jq -r '"\(.status.lastAppliedRevision) \([.status.conditions[]? | select(.type == "Ready")][0].status)"' || true)"
    [[ -n "$wanted" && "$state" == "$wanted True" ]] && break
    ((SECONDS < end)) || { echo "$name is not ready after 30 minutes. Run: task flux-status. Then run this again." >&2; exit 1; }
    sleep 5
  done
  echo "$name: ready"
done
