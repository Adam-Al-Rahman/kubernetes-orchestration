#!/usr/bin/env bash
# Install the packages that the platform needs. Safe to repeat. Run by `task machine`.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
# shellcheck source=scripts/packages.sh
. scripts/packages.sh

memory="$(awk '/^MemTotal/ {print int($2 / 1048576 + 0.5)}' /proc/meminfo)"
((memory >= 8)) || echo "Warning: this machine has $memory GB of memory; 8 GB is the tested minimum."
free="$(df -BG --output=avail / | tail -n 1 | tr -dc 0-9)"
((free >= 40)) || [[ -e .klab/applied.sha256 ]] || echo "Warning: only $free GB of disk is free; 40 GB is recommended."

need curl curl
need git git
need jq jq
need tar tar
need openssl openssl
need restic restic
need python3 python3 python3 python3 python
need ssh openssh-client openssh-clients openssh openssh
if ! [[ -x /usr/sbin/sshd || -x /usr/bin/sshd ]]; then
  # Before it starts for the first time: keys only, and for this machine only.
  sudo install -d -m 755 /etc/ssh/sshd_config.d
  printf '%s\n' 'PasswordAuthentication no' 'KbdInteractiveAuthentication no' 'ListenAddress 127.0.0.1' |
    sudo tee /etc/ssh/sshd_config.d/00-platform.conf >/dev/null
  echo "installing the SSH server"
  install_packages openssh-server openssh-server openssh openssh
  sudo systemctl enable -q --now ssh.service 2>/dev/null || sudo systemctl enable -q --now sshd.service
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || fail "Python 3.11 or newer is needed."
# Lets every program find *.localhost names; browsers and curl already do.
if ! getent hosts git.platform.localhost >/dev/null; then
  if command -v apt-get >/dev/null; then install_packages libnss-myhostname; fi
  getent hosts git.platform.localhost >/dev/null ||
    sed -n 's/^\([a-z-]*\.platform\.localhost\).*/127.0.0.1 \1/p' cluster/gateway/Caddyfile | sort -u | sudo tee -a /etc/hosts >/dev/null
fi
echo "packages: ready"
