#!/usr/bin/env bash
# Bring the data of another machine to an empty one, the way docs/operations.md describes it.
# This takes over the machine: only for CI or a disposable virtual machine.
#   restore.sh FOLDER   what rebuild.sh made: platform.tar.gz, backup-password.txt, expected.json
set -Eeuo pipefail
FROM="$(realpath "$1")"
# shellcheck source=tests/machine.sh
. "$(dirname "${BASH_SOURCE[0]}")/machine.sh"

step "Build an empty platform: ./up"
./up --copy /mnt/copy/platform

step "Restore the backup of the other machine"
mkdir "$WORK/backup"
sudo tar -C "$WORK/backup" -xzf "$FROM/platform.tar.gz"
task restore FROM="$WORK/backup/platform" PASSWORD_FILE="$FROM/backup-password.txt" -- --yes
KUBECONFIG="$PWD/.klab/kubeconfig/platform-lab.yaml" KUBECTL="$(ls ~/.local/share/klab/tools/kubectl/*/kubectl)" \
  python3 -I tests/restore-data.py check "$FROM/expected.json"

step "Everything still works with ./up, and after a restart"
./up
task stop
task start
task verify
task backup-test
step "Passed: the data of another machine works here"
