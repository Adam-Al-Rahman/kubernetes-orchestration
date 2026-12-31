#!/usr/bin/env bash
# Let build jobs build images without root (cluster/ci). Safe to repeat. Run by `task apps`.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
KUBECTL="${KUBECTL:-kubectl}"
sudo install -D -m 644 security/image-builds.json /var/lib/k0s/kubelet/seccomp/image-builds.json
key=runAsGroup value=1000
if [[ "$(cat /sys/module/apparmor/parameters/enabled 2>/dev/null)" == Y ]]; then
  target=/etc/apparmor.d/image-builds
  sudo install -m 644 security/image-builds.apparmor "$target"
  # Before version 4, AppArmor does not know these two lines, and does not need them.
  if ! sudo apparmor_parser -r "$target" 2>/dev/null; then
    sudo sed -i '/^abi /d; /^  userns,/d' "$target"
    sudo apparmor_parser -r "$target"
  fi
  key=appArmorProfile value='{type: Localhost, localhostProfile: image-builds}'
fi
# Flux puts this into cluster/ci/runner.yaml.
"$KUBECTL" -n flux-system create configmap build-jobs --from-literal=BUILDER_KEY="$key" --from-literal=BUILDER_VALUE="$value" --dry-run=client -o yaml |
  "$KUBECTL" apply --server-side --force-conflicts --field-manager=platform-up -f - >/dev/null
echo "image builds: allowed without root"
