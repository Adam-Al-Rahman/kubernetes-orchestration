#!/usr/bin/env bash
set -euo pipefail

# From k0sctl.yaml, through `task bootstrap`.
: "${NODE_IP:?}" "${SSH_HOST:?}" "${SSH_USER:?}" "${SSH_KEY:?}"

if [[ " $(hostname -I) " != *" $NODE_IP "* ]]; then
  echo "Configured WSL node IP $NODE_IP is not assigned to this distribution." >&2
  echo "Current addresses: $(hostname -I)" >&2
  echo "Update privateAddress, api.address/SAN and Cilium k8sServiceHost in k0sctl.yaml." >&2
  exit 1
fi

if [[ ! -r "$SSH_KEY" ]]; then
  echo "SSH key is not readable: $SSH_KEY" >&2
  exit 1
fi

ssh -i "$SSH_KEY" -o BatchMode=yes -o ConnectTimeout=5 \
  -o StrictHostKeyChecking=yes "${SSH_USER}@${SSH_HOST}" true

echo "WSL IP and SSH preflight passed."
