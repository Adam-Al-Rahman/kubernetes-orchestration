#!/usr/bin/env bash
# Install the backup program and its timers on this node. Safe to repeat.
#
# BACKUP_COPY=/path/on/another/drive  second copy (its mount point is found from it)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PASSWORD="$ROOT/.secrets/backup-password.txt"
COPY="${BACKUP_COPY:-}"
CONFIG=/etc/platform-backup/config.json

command -v restic >/dev/null || { echo "restic is not installed. Run: task machine" >&2; exit 1; }
# Without a new choice, the second copy stays where it is.
if [[ -z "$COPY" ]] && sudo test -f "$CONFIG"; then COPY="$(sudo cat "$CONFIG" | jq -r '.copy // ""')"; fi
umask 077
mkdir -p "$ROOT/.secrets"
if [[ ! -s "$PASSWORD" ]]; then
  # A new password could not open the backups that exist.
  if sudo test -s /etc/platform-backup/password; then
    # shellcheck disable=SC2024 # only reading needs root
    sudo cat /etc/platform-backup/password > "$PASSWORD"
  elif sudo test -e /var/backups/platform-lab/config; then
    echo "There are backups, but their password is lost. Put it back into $PASSWORD." >&2
    exit 1
  else
    openssl rand -base64 32 > "$PASSWORD"
  fi
fi

MOUNT=""
if [[ -n "$COPY" ]]; then
  mkdir -p "$COPY"
  MOUNT="$(findmnt -nro TARGET --target "$COPY")"
  [[ "$MOUNT" != / ]] || { echo "$COPY is on the same disk as the platform." >&2; exit 1; }
fi
sudo install -d -m 700 /etc/platform-backup
sudo install -m 600 "$PASSWORD" /etc/platform-backup/password
python3 -I -c 'import json, sys; r, c, m = sys.argv[1:]; print(json.dumps({"repository": "/var/backups/platform-lab", "secrets": r + "/.secrets", "machine": [r + "/k0sctl.yaml", r + "/.klab/k0sctl.template.yaml"], "copy": c, "copy_mount": m}))' \
  "$ROOT" "$COPY" "$MOUNT" | sudo tee "$CONFIG" >/dev/null
# Root runs its own copy, so that editing the project cannot change what root runs.
sudo install -D -m 755 "$ROOT/scripts/platform-backup.py" /usr/local/libexec/platform-backup

unit() { sudo tee "/etc/systemd/system/$1" >/dev/null; sudo chmod 644 "/etc/systemd/system/$1"; }
for JOB in backup restore-test; do
  unit "platform-$JOB.service" <<EOF
[Unit]
Description=Platform $JOB
After=k0scontroller.service
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I /usr/local/libexec/platform-backup $JOB
Nice=10
IOSchedulingClass=idle
TimeoutStartSec=2h
PrivateTmp=true
NoNewPrivileges=true
EOF
done
unit platform-backup.timer <<'EOF'
[Unit]
Description=Platform backup every 6 hours
[Timer]
OnCalendar=00/6:15
Persistent=true
[Install]
WantedBy=timers.target
EOF
unit platform-restore-test.timer <<'EOF'
[Unit]
Description=Platform restore test every week
[Timer]
OnCalendar=Sun 13:00
Persistent=true
[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload
# They start with the computer only when Kubernetes does.
if systemctl is-enabled -q k0scontroller.service; then sudo systemctl enable -q platform-backup.timer platform-restore-test.timer; fi
sudo systemctl start platform-backup.timer platform-restore-test.timer
echo "Backups run every 6 hours. Copy $PASSWORD off this machine: without it no backup can be opened."
