#!/usr/bin/env bash
# Install the Windows notifier for platform alerts on this node. Safe to repeat.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ -x /mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe ]] || { echo "Windows notifications need WSL." >&2; exit 1; }
sudo install -D -m 755 "$ROOT/scripts/alert-notify.py" /usr/local/libexec/platform-alert-notify
unit() { sudo tee "/etc/systemd/system/$1" >/dev/null; sudo chmod 644 "/etc/systemd/system/$1"; }
# It runs as you, because only you can start Windows programs.
unit platform-alerts.service <<EOF
[Unit]
Description=Show platform alerts in Windows
[Service]
Type=oneshot
User=$(id -un)
StateDirectory=platform-alerts
ExecStart=/usr/bin/python3 -I /usr/local/libexec/platform-alert-notify
TimeoutStartSec=60
EOF
unit platform-alerts.timer <<'EOF'
[Unit]
Description=Check for platform alerts every minute
[Timer]
OnBootSec=2min
OnUnitActiveSec=1min
AccuracySec=10s
[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload
if systemctl is-enabled -q k0scontroller.service; then sudo systemctl enable -q platform-alerts.timer; fi
sudo systemctl start platform-alerts.timer
if /usr/bin/python3 -I /usr/local/libexec/platform-alert-notify --test 2>/dev/null; then
  echo "Alerts now appear as Windows notifications."
else
  # The rest of the platform does not depend on this. `task verify` reports it too.
  echo "WARNING: installed, but Windows does not show notifications now." >&2
  echo "WSL may have lost its connection to Windows. In Windows run: wsl --shutdown, then here: task start" >&2
fi
