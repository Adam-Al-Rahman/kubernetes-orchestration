#!/usr/bin/env bash
set -euo pipefail

kubectl get secrets --all-namespaces -o json \
  | kubectl replace -f -

echo "Existing Kubernetes Secrets were rewritten through the API server encryption provider."
