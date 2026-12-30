#!/usr/bin/env bash
# Build the whole platform on an empty machine by following README.md, then test it.
# This takes over the machine: only for CI or a disposable virtual machine.
#   rebuild.sh IMAGES   writes the list of images that ran to the file IMAGES
set -Eeuo pipefail
[ "${CI:-}" = true ] || { echo "refusing to run outside CI; set CI=true on a disposable machine" >&2; exit 2; }
SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGES="$(realpath "$1")"
WORK="$(mktemp -d)"
PLATFORM="$WORK/platform"
# This machine has no GPU and no Windows. Everything else must work.
export VERIFY_SKIP="GPU is offered to containers,alerts are passed on to Windows"
export PATH="$HOME/.local/bin:$PATH"

step() { printf '\n=== %s (%d min)\n' "$1" $((SECONDS / 60)); }

diagnose() {
  step "It failed. What the cluster says"
  set +e
  k get kustomizations,helmreleases -A
  k get pods -A -o wide | grep -vE ' (Running|Completed) '
  k get events -A --field-selector type=Warning --sort-by=.lastTimestamp | tail -n 40
  sudo journalctl -u k0scontroller -u crio --no-pager -n 40 | cut -c1-300
  df -h /
  free -h
  exit 1
}
trap diagnose ERR

k() { sudo k0s kubectl "$@"; }

ready() { # LAYER...; waits until Flux applied the newest commit
  local commit layer
  commit="$(git -C "$PLATFORM" rev-parse HEAD)"
  for layer in "$@"; do
    k -n flux-system wait --for=create "kustomization/$layer" --timeout=10m
    k -n flux-system wait "kustomization/$layer" --timeout=25m \
      --for=jsonpath='{.status.lastAppliedRevision}'="refs/heads/main@sha1:$commit"
    k -n flux-system wait "kustomization/$layer" --for=condition=Ready --timeout=25m
  done
}

publish() { # MESSAGE
  git -C "$PLATFORM" add -A
  git -C "$PLATFORM" commit -q -m "$1"
  git -C "$PLATFORM" push -q origin main
}

step "Prepare the machine"
# CI machines come with Docker, whose firewall klab does not manage here.
sudo systemctl disable --now docker.socket docker.service containerd.service 2>/dev/null || true
sudo nft flush ruleset
sudo mkdir -p /etc/ssh/sshd_config.d
echo 'PasswordAuthentication no' | sudo tee /etc/ssh/sshd_config.d/00-keys-only.conf >/dev/null
sudo systemctl restart ssh
mkdir -p ~/.ssh
ssh-keygen -q -t ed25519 -N '' -f "$WORK/key"
cat "$WORK/key.pub" >> ~/.ssh/authorized_keys
chmod 700 ~/.ssh
chmod 600 ~/.ssh/authorized_keys
chmod go-w ~
ssh-keyscan 127.0.0.1 >> ~/.ssh/known_hosts 2>/dev/null

step "Make a copy for this machine"
ADDRESS="$(ip -o route get 1.1.1.1 | sed -n 's/.* src \([^ ]*\).*/\1/p')"
git clone -q "file://$SOURCE" "$PLATFORM"
cd "$PLATFORM"
git checkout -q -B main
git config user.name rebuild
git config user.email rebuild@example.invalid
git init -q --bare -b main "$WORK/git/platform.git"
git remote set-url origin "$WORK/git/platform.git"
python3 -I tests/git-server.py "$ADDRESS" 8081 "$WORK/git" 2>"$WORK/git-server.log" &
trap 'kill %1 2>/dev/null || true' EXIT
# The changes README.md asks for, and no GPU.
sed -i -e "s/192\.168\.0\.107/$ADDRESS/" -e "s/user: adam-al-rahman/user: $USER/" -e "s|~/.ssh/kubernetes-lab|$WORK/key|" \
  -e "s|https://github.com/Adam-Al-Rahman/kubernetes-orchestration.git|http://$ADDRESS:8081/platform.git|" \
  -e '/nvidia.com\/gpu.present=true/d' -e '/^ *- name: klab-nvidia-device-plugin$/,$d' k0sctl.yaml
rm cluster/platform-system/bootstrap-secrets.yaml cluster/gateway/ca.yaml cluster/apps/postgres-ca.yaml cluster/backends/postgres-ca.crt
# This machine has 4 processors, too few to reserve 2 for one database.
sed -i 's/cpu: "2"/cpu: 500m/' cluster/apps/postgres.yaml
publish "A copy for this machine"

step "1-2. Keys and cluster"
task security-material
# klab 0.1.0 can check for the node before it has registered. A second run continues.
task bootstrap -- --yes || { sleep 20; task bootstrap -- --yes; }
step "3-4. Passwords and certificates"
task seal-bootstrap
task https-authority
task postgres-authority
task validate
publish "Passwords and certificates"
step "5. Infisical"
task reconcile
ready platform-core
k -n infisical-operator wait --for=create secret/infisical-token-reviewer-token --timeout=10m
k -n infisical-operator wait secret/infisical-token-reviewer-token --for=jsonpath='{.data.token}' --timeout=2m
task infisical-setup
ready platform-system platform-operators platform-data platform-core platform-secrets platform-apps platform-backends platform-gateway platform-monitoring
step "6. Websites and backups"
task https-install
task https-trust
# The second copy must be on another disk.
sudo mkdir -p /mnt/copy
sudo mount -t tmpfs -o size=1g,uid="$(id -u)" tmpfs /mnt/copy
task backup-install COPY=/mnt/copy/platform
task backup
task backup-test
step "7. Test everything"
KUBECONFIG="$PLATFORM/.klab/kubeconfig/platform-lab.yaml" KUBECTL="$(echo ~/.local/share/klab/tools/kubectl/*/kubectl)" \
  python3 -I scripts/verify.py --wait
task verify
step "Turn it off and on"
task stop
task start
task verify

k get pods -A -o json | jq -r '[.items[].spec | (.containers + (.initContainers // []))[].image] | unique[]' > "$IMAGES"
step "Passed: the platform was built from nothing"
free -h
df -h /
