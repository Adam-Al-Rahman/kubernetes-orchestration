#!/usr/bin/env bash
# HTTPS for this computer only.
#   https.sh install     listen on 127.0.0.1:443 and forward to the gateway (safe to repeat)
#   https.sh trust       make this Linux and your Windows user trust the authority
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CERT="$ROOT/.secrets/platform-ca.crt"
GATEWAY=10.96.0.43 # clusterIP in cluster/gateway/caddy.yaml

unit() { sudo tee "/etc/systemd/system/$1" >/dev/null; sudo chmod 644 "/etc/systemd/system/$1"; }

case "${1:-}" in
  install)
    unit platform-https.socket <<'EOF'
[Unit]
Description=Platform HTTPS, this computer only
[Socket]
ListenStream=127.0.0.1:443
# CRI-O finds Forgejo's container images through this file only, and WSL writes it again at every start.
ExecStartPost=/bin/sh -c 'grep -q "git.platform.localhost" /etc/hosts || echo "127.0.0.1 git.platform.localhost" >> /etc/hosts'
[Install]
WantedBy=sockets.target
EOF
    unit platform-https.service <<EOF
[Unit]
Description=Forward platform HTTPS to the gateway
Requires=platform-https.socket
After=platform-https.socket
[Service]
ExecStart=/usr/lib/systemd/systemd-socket-proxyd --connections-max=512 $GATEWAY:443
DynamicUser=true
CapabilityBoundingSet=
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateDevices=true
PrivateTmp=true
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
MemoryMax=64M
EOF
    sudo systemctl daemon-reload
    # Restarted, because a running socket keeps its old settings. Its service stops with it.
    if systemctl is-enabled -q k0scontroller.service; then sudo systemctl enable -q platform-https.socket; fi
    sudo systemctl restart platform-https.socket
    # Kubernetes and Podman may then use container images from Forgejo.
    sudo install -D -m 644 "$CERT" /etc/containers/certs.d/git.platform.localhost/ca.crt
    echo "Listening on https://*.platform.localhost (this computer only)."
    ;;
  trust)
    if command -v update-ca-certificates >/dev/null && [[ -d /usr/local/share/ca-certificates ]]; then
      sudo install -m 644 "$CERT" /usr/local/share/ca-certificates/platform-lab.crt
      sudo update-ca-certificates >/dev/null
    elif [[ -d /etc/pki/trust/anchors ]]; then
      sudo install -m 644 "$CERT" /etc/pki/trust/anchors/platform-lab.crt
      sudo update-ca-certificates
    elif [[ -d /etc/pki/ca-trust/source/anchors ]]; then
      sudo install -m 644 "$CERT" /etc/pki/ca-trust/source/anchors/platform-lab.crt
      sudo update-ca-trust
    else
      sudo trust anchor --store "$CERT"
    fi
    if WINDOWS="$(command -v certutil.exe || ls /mnt/c/Windows/System32/certutil.exe 2>/dev/null)"; then
      TEMPORARY="$(cd /mnt/c/Windows && /mnt/c/Windows/System32/cmd.exe /c 'echo %TEMP%' | tr -d '\r')"
      cp "$CERT" "$(wslpath "$TEMPORARY")/platform-ca.crt"
      echo "Windows now asks whether to trust \"Platform Lab Root CA\". Compare the thumbprint, then choose Yes:"
      openssl x509 -in "$CERT" -noout -fingerprint -sha1
      (cd /mnt/c/Windows && "$WINDOWS" -user -addstore Root "$TEMPORARY\\platform-ca.crt")
      rm -f "$(wslpath "$TEMPORARY")/platform-ca.crt"
    fi
    echo "Restart the browser, then open https://grafana.platform.localhost"
    ;;
  *) echo "Usage: $0 install | trust" >&2; exit 2 ;;
esac
