#!/usr/bin/env bash
# Build the whole platform on an empty machine with ./up, then test it.
# This takes over the machine: only for CI or a disposable virtual machine.
#   rebuild.sh IMAGES   writes the list of images that ran to the file IMAGES
set -Eeuo pipefail
[ "${CI:-}" = true ] || { echo "refusing to run outside CI; set CI=true on a disposable machine" >&2; exit 2; }
SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGES="$(realpath "$1")"
WORK="$(mktemp -d)"
PLATFORM="$WORK/platform"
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

step "Prepare the machine"
# CI machines come with Docker, whose firewall klab does not manage here.
sudo systemctl disable --now docker.socket docker.service containerd.service 2>/dev/null || true
sudo nft flush ruleset
printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\n' | sudo tee /etc/ssh/sshd_config.d/00-platform.conf >/dev/null
sudo systemctl restart ssh
chmod go-w ~
mkdir -p ~/.ssh
chmod 700 ~/.ssh
printf '# a last line without an end' >> ~/.ssh/authorized_keys

step "A repository with this version"
ADDRESS="$(ip -o route get 1.1.1.1 | sed -n 's/.* src \([^ ]*\).*/\1/p')"
git clone -q "file://$SOURCE" "$PLATFORM"
cd "$PLATFORM"
git checkout -q -B main
git init -q --bare -b main "$WORK/git/platform.git"
python3 -I tests/git-server.py "$ADDRESS" 8081 "$WORK/git" 2>"$WORK/git-server.log" &
trap 'kill %1 2>/dev/null || true' EXIT
# Flux normally reads GitHub, which does not have this version yet.
sed -i "s|https://github.com/Adam-Al-Rahman/kubernetes-orchestration.git|http://$ADDRESS:8081/platform.git|" k0sctl.template.yaml
git -c user.name=rebuild -c user.email=rebuild@example.invalid commit -qam "Read this copy"
git push -q "$WORK/git/platform.git" main

step "Build everything: ./up"
# The second copy must be on another disk.
sudo mkdir -p /mnt/copy
sudo mount -t tmpfs -o size=1g,uid="$(id -u)" tmpfs /mnt/copy
./up --copy /mnt/copy/platform
[ -z "$(git status --porcelain)" ] || { echo "./up changed files that are in Git:"; git status --short; exit 1; }

step "Again: nothing may change"
started() { systemctl show k0scontroller crio -p ActiveEnterTimestampMonotonic; }
before="$(started)"
./up
[ "$before" = "$(started)" ]

step "Carry over a change of the template"
sed -i 's/terminated-pod-gc-threshold: "10"/terminated-pod-gc-threshold: "11"/' k0sctl.template.yaml
./up
grep -q 'threshold: "11"' k0sctl.yaml
grep -q 'terminated-pod-gc-threshold=11' <<<"$(pgrep -af kube-controller-manager)"
git checkout -q k0sctl.template.yaml

step "Lost secrets are reported, not replaced"
mv .secrets/postgres-ca.key "$WORK/"
if ./up; then echo "./up made a new key beside an existing cluster" >&2; exit 1; fi
[ ! -e .secrets/postgres-ca.key ]
mv "$WORK/postgres-ca.key" .secrets/

step "Turn it off, and on with ./up"
task stop
./up

step "Turn it off and on"
task stop
task start
task verify

k get pods -A -o json | jq -r '[.items[].spec | (.containers + (.initContainers // []))[].image] | unique[]' > "$IMAGES"
step "Passed: the platform was built from nothing"
free -h
df -h /
