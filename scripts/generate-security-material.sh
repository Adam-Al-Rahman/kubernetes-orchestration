#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

command -v openssl >/dev/null || { echo "openssl is required" >&2; exit 1; }
mkdir -p .secrets
chmod 700 .secrets

if [[ -s .secrets/encryption-config.yaml ]]; then
  echo "Existing encryption key found; refusing to overwrite it."
  echo "Keep this key safe: losing it makes encrypted Kubernetes Secrets unrecoverable."
  exit 0
fi

KEY="$(openssl rand -base64 32 | tr -d '\n')"
umask 077
cat > .secrets/encryption-config.yaml <<EOF
apiVersion: apiserver.config.k8s.io/v1
kind: EncryptionConfiguration
resources:
  - resources:
      - secrets
    providers:
      - secretbox:
          keys:
            - name: key-1
              secret: ${KEY}
      - identity: {}
EOF
chmod 600 .secrets/encryption-config.yaml

cat > .secrets/KEY-RECOVERY-IMPORTANT.txt <<'EOF'
KUBERNETES API ENCRYPTION KEY RECOVERY

The encryption-config.yaml file is required to decrypt Kubernetes Secrets at rest.
Keep an encrypted/offline backup of both files. Do not commit either to Git.
Losing this key can make the Secret data in etcd unrecoverable.
EOF
chmod 600 .secrets/KEY-RECOVERY-IMPORTANT.txt

echo "Generated .secrets/encryption-config.yaml (secretbox, 256-bit key)."
echo "Back it up securely. It is intentionally excluded from Git."
