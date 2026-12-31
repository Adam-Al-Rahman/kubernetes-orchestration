#!/usr/bin/env bash
# Make k0sctl.yaml for this machine from the template, or carry changes of the template over to it.
# Safe to repeat. Run by `task config`.
#   config.sh [--gpu none] [--private-address IP]   only for a new cluster
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
# shellcheck source=scripts/packages.sh
. scripts/packages.sh
: "${KLAB:?}" "${CONFIG:?}" "${SSH_KEY:?}"
TEMPLATE=k0sctl.template.yaml
BASE=.klab/k0sctl.template.yaml # the template that k0sctl.yaml was last made from
mkdir -p .klab

if [[ ! -e "$CONFIG" ]]; then
  "$KLAB" --config "$CONFIG" cluster init --template "$TEMPLATE" --key "$SSH_KEY" "$@"
  cp "$TEMPLATE" "$BASE"
elif (($#)); then
  fail "$CONFIG already exists, so GPU and ADDRESS have no effect. Change that file instead."
elif [[ ! -e "$BASE" ]]; then
  fail "$BASE is missing, so changes of $TEMPLATE cannot be carried over to $CONFIG." \
    "Compare the two files by hand, then run: cp $TEMPLATE $BASE"
elif cmp -s "$TEMPLATE" "$BASE"; then
  echo "$CONFIG: unchanged"
else
  # Keeps what is specific to this machine, and the nodes that klab added.
  if ! git merge-file -p "$CONFIG" "$BASE" "$TEMPLATE" > "$CONFIG.new" ||
    ! "$KLAB" --config "$CONFIG.new" cluster validate >/dev/null; then
    rm -f "$CONFIG.new"
    fail "The changes of $TEMPLATE do not fit into $CONFIG. Make them there by hand, then run: cp $TEMPLATE $BASE"
  fi
  cp "$CONFIG" .klab/k0sctl.before-merge.yaml
  mv "$CONFIG.new" "$CONFIG"
  cp "$TEMPLATE" "$BASE"
  echo "carried the changes of $TEMPLATE over to $CONFIG"
fi
address="$(sed -n 's/^ *privateAddress: *"\{0,1\}\([^" ]*\).*/\1/p' "$CONFIG" | head -n 1)"
[[ " $(hostname -I 2>/dev/null || ip -o addr | awk '{sub("/.*", "", $4); print $4}' | tr '\n' ' ') " == *" $address "* ]] ||
  fail "The cluster uses the address $address, which this machine no longer has. Give it that address again." \
    "On WSL, 'networkingMode=mirrored' in .wslconfig keeps the address of Windows; see docs/operations.md."
