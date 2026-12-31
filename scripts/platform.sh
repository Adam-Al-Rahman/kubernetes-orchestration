#!/usr/bin/env bash
# Turn the whole platform on this computer on or off. No data is removed.
#   platform.sh start | stop
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KUBECTL="${KUBECTL:-kubectl}"
CRUN=(sudo /usr/local/bin/crun --root /run/crun)
TIMERS=(platform-alerts.timer platform-backup.timer platform-restore-test.timer)
JOBS=(platform-backup.service platform-restore-test.service)
# These keep data: they stop last, and are never forced.
DATA='^(postgres|valkey|rustfs)$'
# Ignores the stop signal once Kubernetes is off. It stores nothing.
STUBBORN='^konnectivity-agent$'

installed() { systemctl cat "$1" >/dev/null 2>&1; }

running() { # ids of the running containers
  # Listing fails when a container disappears halfway. Try again: an incomplete
  # list would make a running container look stopped.
  local list
  for _ in $(seq 20); do
    if list="$("${CRUN[@]}" list -f json 2>/dev/null)"; then
      jq -r '.[]? | select(.status == "running") | .id' <<<"$list"
      return
    fi
    sleep 0.5
  done
  echo "Cannot list the containers." >&2
  return 1
}

named() { # "id name" of every running container; one without a name is a pod's own helper
  local id ids
  ids="$(running)" || return 1
  for id in $ids; do
    "${CRUN[@]}" state "$id" 2>/dev/null |
      jq -r '"\(.id) \(.annotations["io.kubernetes.container.name"] // "pod")"' || true
  done
}

wait_gone() { # SECONDS ID...; prints the ids that are still running
  local end=$((SECONDS + $1)) left up; shift
  while :; do
    up="$(running)" || return 1
    left="$(grep -Fxf <(printf '%s\n' "$@") <<<"$up" || true)"
    [[ -z "$left" || $SECONDS -ge $end ]] && break
    sleep 1
  done
  printf '%s' "$left"
}

signal() { # SIGNAL ID...
  local sig="$1" id; shift
  for id in "$@"; do "${CRUN[@]}" kill "$id" "$sig" 2>/dev/null || true; done
}

start() {
  installed k0scontroller.service || { echo "Kubernetes is not installed here. Run: ./up" >&2; exit 1; }
  sudo systemctl start crio.service k0scontroller.service
  # Before the wait: images on Forgejo are fetched through it, so some applications cannot start without it.
  if installed platform-https.socket; then sudo systemctl start platform-https.socket; fi
  echo "Kubernetes started. Waiting for the applications (up to 10 minutes)..."
  local end=$((SECONDS + 600)) pods waiting="the Kubernetes API"
  while :; do
    # After a stop, Kubernetes reports the old containers as ready for a while.
    # A pod counts only when the containers it reports are really running.
    if pods="$("$KUBECTL" get pods -A -o json --request-timeout=5s 2>/dev/null)"; then
      waiting="$(jq -r --arg running "$(running)" '
        ($running | split("\n")) as $up
        | if (.items | length) == 0 then "pods" else .items[] end
        | if type == "string" then . else
            select(.status.phase != "Succeeded" and .status.phase != "Failed" and .metadata.namespace != "forgejo-runner")
            | select(([.status.containerStatuses[]? | .ready and ((.containerID // "" | sub("^cri-o://"; "")) as $id | $up | index($id) != null)]
                      | length > 0 and all) | not)
            | "\(.metadata.namespace)/\(.metadata.name)" end' <<<"$pods")"
      [[ -z "$waiting" ]] && break
    fi
    if ((SECONDS >= end)); then
      printf 'Not ready after 10 minutes:\n%s\nRun: task logs\n' "$waiting" >&2
      exit 1
    fi
    sleep 3
  done
  # After the applications, so that starting up does not raise alerts.
  local unit
  for unit in "${TIMERS[@]}"; do
    if installed "$unit"; then sudo systemctl start "$unit"; fi
  done
  # After a restore, Forgejo may not know the tokens of the build jobs.
  KUBECTL="$KUBECTL" python3 -I "$ROOT/scripts/runner-setup.py"
  echo "Applications are ready. Waiting for Flux, the websites and monitoring (up to 5 minutes)..."
  KUBECTL="$KUBECTL" python3 -I "$ROOT/scripts/verify.py" --wait
  echo "The platform is running. Test everything with: task verify"
}

stop() {
  local unit list left
  for unit in "${TIMERS[@]}"; do
    if installed "$unit"; then sudo systemctl stop "$unit"; fi
  done
  for unit in "${JOBS[@]}"; do
    while [[ "$(systemctl is-active "$unit" || true)" == activating ]]; do
      echo "Waiting for $unit to finish..."
      sleep 5
    done
  done
  if command -v podman >/dev/null; then bash "$ROOT/scripts/dashboard.sh" stop; fi
  if installed platform-https.socket; then
    sudo systemctl stop platform-https.socket platform-https.service
  fi
  # First, or it would start the containers again.
  if installed k0scontroller.service; then sudo systemctl stop k0scontroller.service; fi

  list="$(named)"
  local apps data stubborn
  mapfile -t apps < <(awk -v d="$DATA" -v s="$STUBBORN" 'NF && $2 !~ d && $2 !~ s {print $1}' <<<"$list")
  mapfile -t data < <(awk -v d="$DATA" 'NF && $2 ~ d {print $1}' <<<"$list")
  mapfile -t stubborn < <(awk -v s="$STUBBORN" 'NF && $2 ~ s {print $1}' <<<"$list")

  if ((${#apps[@]})); then
    echo "Stopping ${#apps[@]} application containers..."
    signal SIGTERM "${apps[@]}"
    left="$(wait_gone 45 "${apps[@]}")"
    if [[ -n "$left" ]]; then
      echo "Forcing these to stop:"
      grep -F "$left" <<<"$list" | cut -d' ' -f2
      mapfile -t apps <<<"$left"
      signal SIGKILL "${apps[@]}"
    fi
  fi
  if ((${#data[@]})); then
    echo "Stopping ${#data[@]} databases and storage containers..."
    signal SIGTERM "${data[@]}"
    left="$(wait_gone 240 "${data[@]}")"
    if [[ -n "$left" ]]; then
      echo "Still closing after 4 minutes, and not forced, to protect the data:" >&2
      grep -F "$left" <<<"$list" | cut -d' ' -f2 >&2
      echo "Wait a little, then run: task stop" >&2
      exit 1
    fi
  fi
  if ((${#stubborn[@]})); then signal SIGKILL "${stubborn[@]}"; fi
  left="$(running)"
  if [[ -n "$left" ]]; then mapfile -t apps <<<"$left"; left="$(wait_gone 10 "${apps[@]}")"; fi
  if [[ -n "$left" ]]; then
    printf 'Still running:\n%s\n' "$left" >&2
    exit 1
  fi
  # CRI-O stays on, empty. Restarted without Cilium it would wait 30 seconds for
  # each old pod, more than ten minutes in all. A restart of the computer is not affected.
  echo "The platform is stopped. Your data is kept. Start it with: task start"
}

case "${1:-}" in
  start) start ;;
  stop) stop ;;
  *) echo "Usage: $0 start | stop" >&2; exit 2 ;;
esac
