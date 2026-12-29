#!/usr/bin/env bash
# Back up or restore the Sealed Secrets private keys. Without them, the
# SealedSecrets committed to Git cannot be decrypted by a rebuilt cluster.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FILE="$ROOT/.secrets/sealed-secrets-key.yaml"

case "${1:-}" in
  backup)
    umask 077
    mkdir -p "$ROOT/.secrets"
    TMP="$(mktemp "$ROOT/.secrets/.sealed-secrets-key.XXXXXX")"
    trap 'rm -f "$TMP"' EXIT
    # Drop server-assigned fields so the file applies to a new cluster.
    kubectl -n kube-system get secret \
      -l sealedsecrets.bitnami.com/sealed-secrets-key=active -o yaml \
      | sed -E '/^    (resourceVersion|uid|creationTimestamp):/d' > "$TMP"
    # kubectl exits 0 with an empty list when nothing matches. Never let that
    # replace a good backup.
    COUNT="$(grep -c '^    tls\.key: .' "$TMP" || true)"
    if [[ "$COUNT" -lt 1 ]]; then
      echo "No sealing key found; the existing backup (if any) was left untouched." >&2
      echo "Is the sealed-secrets controller running in kube-system?" >&2
      exit 1
    fi
    mv "$TMP" "$FILE"
    echo "Backed up $COUNT sealing key(s) to $FILE"
    echo "This file is not encrypted. Move a copy to safe storage outside WSL."
    ;;
  restore)
    if ! grep -q '^    tls\.key: .' "$FILE" 2>/dev/null; then
      echo "$FILE is missing or contains no sealing key." >&2
      exit 1
    fi
    kubectl apply -f "$FILE"
    # The controller only loads keys at startup.
    kubectl -n kube-system rollout restart deployment/sealed-secrets-controller
    kubectl -n kube-system rollout status deployment/sealed-secrets-controller --timeout=5m
    ;;
  *) echo "Usage: $0 backup | restore" >&2; exit 2 ;;
esac
