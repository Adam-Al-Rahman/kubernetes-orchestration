#!/usr/bin/env bash
# Let klab log in to this machine over SSH. Safe to repeat. Run by `task ssh-key`.
# klab works over SSH, also here, so that adding other machines works the same way.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
# shellcheck source=scripts/packages.sh
. scripts/packages.sh
: "${SSH_KEY:?}"

install -d -m 700 "$HOME/.ssh"
if [[ ! -e "$SSH_KEY" ]]; then
  ssh-keygen -q -t ed25519 -N '' -C "klab on $(uname -n)" -f "$SSH_KEY"
fi
# Also for a key that you made yourself.
public="$(ssh-keygen -y -P '' -f "$SSH_KEY" 2>/dev/null)" || fail "$SSH_KEY cannot be used. It must be a private key without a passphrase."
keys="$HOME/.ssh/authorized_keys"
if ! grep -qsF "$(cut -d' ' -f2 <<<"$public")" "$keys"; then
  # A last line without an end would run into the new one.
  if [[ -s "$keys" && -n "$(tail -c 1 "$keys")" ]]; then echo >> "$keys"; fi
  # The key works from this machine only.
  echo "from=\"127.0.0.1,::1\" $public" >> "$keys"
  chmod 600 "$keys"
  echo "allowed $SSH_KEY to log in, from this machine only"
fi
if ! timeout 3 bash -c '</dev/tcp/127.0.0.1/22' 2>/dev/null; then
  sudo systemctl enable -q --now ssh.service 2>/dev/null || sudo systemctl enable -q --now sshd.service
fi
# Ask the server itself: several settings together decide this.
offered="$(ssh -o PreferredAuthentications=none -o StrictHostKeyChecking=accept-new -o ConnectTimeout=5 127.0.0.1 true 2>&1 || true)"
if [[ "$offered" == *password* || "$offered" == *keyboard-interactive* ]]; then
  fail "SSH on this machine accepts passwords. Together with sudo without a password that is too weak." \
    "Make sure that you can log in with a key, then run these two commands and this again:" \
    "  printf 'PasswordAuthentication no\\nKbdInteractiveAuthentication no\\n' | sudo tee /etc/ssh/sshd_config.d/00-platform.conf" \
    "  sudo systemctl reload ssh || sudo systemctl reload sshd"
fi
for _ in 1 2 3 4 5; do
  if ssh -i "$SSH_KEY" -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new 127.0.0.1 true; then break; fi
  sleep 1
done
ssh -i "$SSH_KEY" -o BatchMode=yes -o ConnectTimeout=5 127.0.0.1 true || fail "Cannot log in to 127.0.0.1 with $SSH_KEY."
echo "klab can log in to this machine"
