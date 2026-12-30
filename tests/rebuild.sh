#!/usr/bin/env bash
# Build the whole platform on an empty machine with ./up, then test it.
# This takes over the machine: only for CI or a disposable virtual machine.
#   rebuild.sh IMAGES BACKUP   writes the list of images that ran, and a backup with test data for restore.sh
set -Eeuo pipefail
IMAGES="$(realpath "$1")" BACKUP="$(realpath "$2")"
# shellcheck source=tests/machine.sh
. "$(dirname "${BASH_SOURCE[0]}")/machine.sh"

# Infisical prepares its database at its first start. Stop it halfway: ./up has to manage that.
interrupt() {
  local sql="k -n infisical exec postgres-1 -c postgres -- psql -XAt -d infisical -c" done_
  for _ in $(seq 9000); do
    done_="$($sql 'select count(*) from infisical_migrations' 2>/dev/null || true)"
    if [ "${done_:-0}" -ge 50 ]; then
      k -n infisical delete pod -l component=infisical --grace-period=0 --force
      echo "stopped after $done_ steps, lock $($sql 'select is_locked from infisical_migrations_lock')"
      return
    fi
    sleep 0.2
  done
}
interrupt > "$WORK/interrupted" 2>&1 &

step "Build everything: ./up"
./up --copy /mnt/copy/platform
cat "$WORK/interrupted"
grep -q 'lock 1$' "$WORK/interrupted"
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
step "Go back to an earlier backup"
data() { KUBECONFIG="$PWD/.klab/kubeconfig/platform-lab.yaml" KUBECTL="$(ls ~/.local/share/klab/tools/kubectl/*/kubectl)" python3 -I tests/restore-data.py "$@"; }
data write "$WORK/expected.json"
task backup
sudo tar -C /mnt/copy -czf "$BACKUP" platform
data change "$WORK/expected.json"
echo wrong > "$WORK/wrong-password"
if task restore PASSWORD_FILE="$WORK/wrong-password" -- --yes; then echo "a wrong password was accepted" >&2; exit 1; fi
task restore CHECK=1
if data check "$WORK/expected.json"; then echo "the check changed something, or the test finds nothing" >&2; exit 1; fi
snapshot="$(sudo restic -r /var/backups/platform-lab --password-file /etc/platform-backup/password --no-lock snapshots --json | jq -r 'max_by(.time).short_id')"
task restore -- --yes
data check "$WORK/expected.json"

step "Finish a restore that stopped halfway"
data change "$WORK/expected.json"
k -n postgres exec postgres-1 -c postgres -- psql -Xqc 'alter database shop_dev rename to restore_old_shop_dev'
if task backup; then echo "a half-restored platform was backed up" >&2; exit 1; fi
task restore SNAPSHOT="$snapshot" -- --yes --without-backup
data check "$WORK/expected.json"

cp .secrets/backup-password.txt "$WORK/expected.json" "$(dirname "$BACKUP")/"
step "Passed: the platform was built from nothing"
free -h
df -h /
