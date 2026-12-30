# Used by rebuild.sh and restore.sh: turns an empty CI machine into one like yours, and makes
# a repository with this version. Leaves the shell in that repository.
# shellcheck shell=bash
[ "${CI:-}" = true ] || { echo "refusing to run outside CI; set CI=true on a disposable machine" >&2; exit 2; }
SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Not in /tmp, which the backup service cannot see.
WORK="$(mktemp -d -p "$HOME")"
PLATFORM="$WORK/platform"
export PATH="$HOME/.local/bin:$PATH"

step() { printf '\n=== %s (%d min)\n' "$1" $((SECONDS / 60)); }

diagnose() {
  step "It failed. What the cluster says"
  set +e
  k get kustomizations,helmreleases -A
  k get pods -A -o wide | grep -vE ' (Running|Completed) '
  k get events -A --field-selector type=Warning --sort-by=.lastTimestamp | tail -n 40
  cat "$WORK/interrupted" 2>/dev/null
  k -n infisical get pods
  # Without its long lines, which may contain more than the message.
  k -n infisical logs deploy/infisical-infisical-standalone-infisical --tail=30 | cut -c1-300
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
cd "$PLATFORM" || exit 1
git checkout -q -B main
git init -q --bare -b main "$WORK/git/platform.git"
python3 -I tests/git-server.py "$ADDRESS" 8081 "$WORK/git" 2>"$WORK/git-server.log" &
trap 'kill %1 2>/dev/null || true' EXIT
# Flux normally reads GitHub, which does not have this version yet.
sed -i "s|https://github.com/Adam-Al-Rahman/kubernetes-orchestration.git|http://$ADDRESS:8081/platform.git|" k0sctl.template.yaml
git -c user.name=rebuild -c user.email=rebuild@example.invalid commit -qam "Read this copy"
git push -q "$WORK/git/platform.git" main
# The second copy must be on another disk.
sudo mkdir -p /mnt/copy
sudo mount -t tmpfs -o size=2g,uid="$(id -u)" tmpfs /mnt/copy
