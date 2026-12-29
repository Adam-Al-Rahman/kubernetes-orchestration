#!/usr/bin/env bash
# View the cluster in KubeGlass (https://kubeglass.com), read-only, on this computer only.
#   dashboard.sh start | stop
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KUBECTL="${KUBECTL:-kubectl}"
# 1.1.2; its build attestation was checked with `gh attestation verify`.
IMAGE="ghcr.io/kubeglass/kubeglass@sha256:f7e33dbba4ca8da82bf9c035a8533c8b8639ef444e7fdedea8068c33590d3088"
CONFIG="$ROOT/.klab/kubeconfig/viewer.yaml"

case "${1:-start}" in
  start)
    umask 077
    TOKEN="$("$KUBECTL" -n platform-viewer create token viewer --duration=168h)"
    "$KUBECTL" config view --raw --minify -o json | TOKEN="$TOKEN" python3 -I -c '
import json, os, sys
config = json.load(sys.stdin)
config["users"] = [{"name": "viewer", "user": {"token": os.environ["TOKEN"]}}]
config["contexts"][0]["context"]["user"] = "viewer"
cluster = config["clusters"][0]["cluster"]
# Inside the container 127.0.0.1 is the container itself. Podman gives the host
# this name; the certificate is still checked, against "localhost".
cluster["server"] = "https://host.containers.internal:" + cluster["server"].rsplit(":", 1)[1]
cluster["tls-server-name"] = "localhost"
print(json.dumps(config))' > "$CONFIG"
    # The container sees that one file, not your home folder or admin login.
    podman run -d --replace --name kubeglass --userns=keep-id:uid=65532,gid=65532 \
      --read-only --cap-drop=all --security-opt=no-new-privileges --memory=512m --pids-limit=256 \
      -p 127.0.0.1:8090:8090 -v "$CONFIG:/kubeconfig:ro" --tmpfs /home/nonroot/.kubeglass:mode=0777 \
      -e KUBEGLASS_UPDATE_CHECK=false "$IMAGE" -kubeconfig /kubeconfig -read-only -no-browser >/dev/null
    for _ in $(seq 30); do
      if curl -fsS -m 2 http://127.0.0.1:8090/healthz >/dev/null 2>&1; then
        echo "Open http://localhost:8090 (the login lasts 7 days; run this again to renew it)"
        exit 0
      fi
      sleep 1
    done
    podman logs --tail 20 kubeglass >&2
    exit 1
    ;;
  stop)
    podman rm -f kubeglass >/dev/null
    rm -f "$CONFIG"
    echo "Dashboard stopped."
    ;;
  *) echo "Usage: $0 start | stop" >&2; exit 2 ;;
esac
