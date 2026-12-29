#!/usr/bin/env bash
# Read-only diagnostics that work without the Kubernetes API or konnectivity.
# Runs on the node over the same SSH path that klab uses.
set -euo pipefail

usage() { echo "Usage: $0 logs | node-logs <name> | cluster-net | firewall-check" >&2; exit 2; }

if [[ "${1:-}" != "--on-node" ]]; then
  MODE="${1:-}"; NAME="${2:-}"
  case "$MODE" in
    logs|cluster-net|firewall-check) ;;
    node-logs) [[ "$NAME" =~ ^[A-Za-z0-9._-]+$ ]] || usage ;;
    *) usage ;;
  esac
  # From k0sctl.yaml, through the task that runs this.
  : "${SSH_HOST:?}" "${SSH_USER:?}" "${SSH_KEY:?}"
  exec ssh -i "$SSH_KEY" -o BatchMode=yes -o ConnectTimeout=5 \
    -o StrictHostKeyChecking=yes "${SSH_USER}@${SSH_HOST}" \
    "sudo -n bash -s -- --on-node $MODE $NAME" < "${BASH_SOURCE[0]}"
fi

MODE="$2"; NAME="${3:-}"

controller_logs() {
  # journald keeps these entries even after k0sctl resets a failed install.
  echo "── last service events ──"
  journalctl -u k0scontroller --no-pager -o short-iso -n 20000 2>/dev/null \
    | grep -aE 'systemd\[1\]: ' | tail -n 6 || true
  echo; echo "── most frequent recent errors ──"
  journalctl -u k0scontroller --no-pager -o cat -n 20000 2>/dev/null \
    | grep -av 'FLAG: ' \
    | grep -aE 'level=(error|fatal)|msg="E[0-9]{4} |panic|command failed' \
    | sed -E 's/^time="[^"]*" //; s/[EIWF][0-9]{4} [0-9:.]+ +[0-9]+ //' \
    | cut -c1-400 | sort | uniq -c | sort -rn | head -n 25 || true
}

node_logs() {
  local file found=0
  # /var/log/pods/<namespace>_<pod>_<uid>/<container>/<restart>.log
  while IFS= read -r file; do
    found=1
    echo "── ${file#/var/log/pods/} ──"
    tail -n 50 "$file"
    echo
  done < <(find /var/log/pods -name '*.log' -path "*$NAME*" 2>/dev/null | sort)
  if [[ "$found" == 0 ]]; then
    echo "No pod log matches '$NAME'. Pods with logs on this node:"
    find /var/log/pods -mindepth 1 -maxdepth 1 -printf '  %f\n' 2>/dev/null | sort
    exit 1
  fi
}

firewall_check() {
  local family table chain hook rules failed=0 seen=0
  command -v nft >/dev/null || { echo "nft is not installed; nothing to check"; return 0; }
  while read -r family table chain hook; do
    seen=1
    if [[ "$hook" == output ]]; then
      echo "PROBLEM: $family $table $chain drops outgoing traffic; klab does not manage this"
      failed=1; continue
    fi
    rules="$(nft list chain "$family" "$table" "$chain" 2>/dev/null || true)"
    # With Docker, klab places its rules in DOCKER-USER instead. Read those with
    # iptables, because nft does not print iptables comments.
    if grep -q 'jump DOCKER-USER' <<<"$rules"; then
      case "$family" in
        ip) rules="$(iptables -S DOCKER-USER 2>/dev/null || true)" ;;
        ip6) rules="$(ip6tables -S DOCKER-USER 2>/dev/null || true)" ;;
      esac
    fi
    if grep -q 'klab-' <<<"$rules"; then
      echo "ok: $family $table $chain ($hook) drops by default and has klab allowances"
    else
      echo "PROBLEM: $family $table $chain ($hook) drops by default without klab allowances"
      failed=1
    fi
  done < <(nft list ruleset 2>/dev/null | awk '
    $1 == "table" { family=$2; table=$3 }
    $1 == "chain" { chain=$2 }
    /type filter hook (input|forward|output)/ && /policy drop/ {
      match($0, /hook (input|forward|output)/)
      print family, table, chain, substr($0, RSTART + 5, RLENGTH - 5)
    }')
  [[ "$seen" == 1 ]] || echo "ok: no default-drop chains"
  if [[ "$failed" == 1 ]]; then
    echo "Repair with: klab cluster apply"
    return 1
  fi
}

cluster_net() {
  local failed=0 port state
  echo "── host firewall ──"; firewall_check || failed=1
  echo; echo "── /var/run/netns propagation (must be shared) ──"
  state="$(findmnt -no PROPAGATION --target /var/run/netns 2>/dev/null | tail -n 1 || true)"
  echo "${state:-missing}"; [[ "$state" == *shared* ]] || failed=1
  echo; echo "── control-plane ports ──"
  for port in 6443 8132; do
    if [[ -n "$(ss -Hlnt "sport = :$port")" ]]; then echo "ok: $port listening"
    else echo "PROBLEM: nothing listens on $port"; failed=1; fi
  done
  echo; echo "── Cilium agent ──"
  if [[ -S /var/run/cilium/cilium.sock ]] \
    && state="$(curl -fsS -m 5 --unix-socket /var/run/cilium/cilium.sock http://localhost/v1/healthz 2>/dev/null)"; then
    python3 -I -c '
import json, sys
d = json.load(sys.stdin)
ok = True
for key in ("cilium", "kubernetes", "container-runtime", "kvstore"):
    if isinstance(d.get(key), dict):
        s = d[key]; print(key + ":", s.get("state"), s.get("msg") or "")
        ok = ok and s.get("state") in ("Ok", "Disabled")
print("kube-proxy replacement:", (d.get("kube-proxy-replacement") or {}).get("mode"))
sys.exit(0 if ok else 1)' <<<"$state" || failed=1
  else
    echo "PROBLEM: the agent is not answering; try: task node-logs NAME=cilium"; failed=1
  fi
  return "$failed"
}

case "$MODE" in
  logs) controller_logs ;;
  node-logs) node_logs ;;
  firewall-check) firewall_check ;;
  cluster-net) cluster_net ;;
esac
