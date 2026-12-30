#!/usr/bin/env python3
"""Show platform alerts as Windows notifications.

Runs every minute on the node, outside Kubernetes, so that it can also report that
the platform itself stopped. `task alerts-install` installs it.

  alert-notify.py          notify about new and solved alerts
  alert-notify.py --test   show one test notification
"""
import base64, json, os, pathlib, subprocess, sys, time, urllib.request

ALERTS = "http://10.96.0.93:9093/api/v2/alerts?active=true&silenced=false&inhibited=false"  # clusterIP in cluster/monitoring/metrics.yaml
STATE = pathlib.Path(os.environ.get("STATE_DIRECTORY", "/tmp")) / "alerts.json"
POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
REMIND, STARTUP, PATIENCE = 12 * 3600, 600, 5  # seconds, seconds after boot, failed attempts
# The text is passed as data (base64 JSON) and never becomes part of the script.
SCRIPT = """
$t = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('%s')) | ConvertFrom-Json
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime]
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('ToastText02')
$n = $x.GetElementsByTagName('text')
[void]$n.Item(0).AppendChild($x.CreateTextNode($t.title))
[void]$n.Item(1).AppendChild($x.CreateTextNode($t.body))
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def notify(title, body):
    text = base64.b64encode(json.dumps({"title": title[:120], "body": body[:400]}).encode()).decode()
    script = base64.b64encode((SCRIPT % text).encode("utf-16-le")).decode()
    # WSL sometimes fails to start a Windows program; the next try usually works.
    for attempt in range(3):
        result = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-EncodedCommand", script],
                                cwd="/mnt/c/Windows", check=False, timeout=45, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode == 0:
            print("shown:", title)
            return
        time.sleep(attempt + 1)
    sys.exit("WSL could not start PowerShell in Windows; trying again in a minute.")


def current(state):
    """The active alerts, or one alert of our own when nothing answers."""
    try:
        with urllib.request.urlopen(ALERTS, timeout=10) as response:
            alerts = json.load(response)
    except (OSError, ValueError):
        state["failures"] = state.get("failures", 0) + 1
        starting = float(pathlib.Path("/proc/uptime").read_text().split()[0]) < STARTUP
        if starting or state["failures"] < PATIENCE:
            return None
        return {"platform": {"severity": "critical", "summary": "The platform or its monitoring does not answer",
                             "action": "Run: task verify"}}
    state["failures"] = 0
    return {a["fingerprint"]: {"severity": a["labels"].get("severity", "warning"),
                               "summary": a["annotations"].get("summary", a["labels"].get("alertname", "Alert")),
                               "action": a["annotations"].get("action", "")} for a in alerts}


def main():
    if sys.argv[1:] == ["--test"]:
        return notify("Platform: test", "Alerts from your platform will look like this.")
    try:
        state = json.loads(STATE.read_text())
    except (OSError, ValueError):
        state = {}
    known, alerts, now = state.get("known", {}), current(state), time.time()
    if alerts is not None:
        due = [k for k in alerts if now - known.get(k, {}).get("told", 0) > REMIND]
        solved = [k for k in known if k not in alerts]
        # The state is only updated after Windows accepted the notification.
        if due:
            worst = "critical" if any(alerts[k]["severity"] == "critical" for k in due) else "warning"
            first = alerts[sorted(due, key=lambda k: alerts[k]["severity"])[0]]
            body = f"{first['summary']}. {first['action']}" if len(due) == 1 else "\n".join(alerts[k]["summary"] for k in due[:4])
            notify(f"Platform {worst}: {len(due)} problem{'s' * (len(due) > 1)}", body)
        elif solved:
            notify("Platform: solved", "\n".join(known[k]["summary"] for k in solved[:4]))
        state["known"] = {k: {**a, "told": now if k in due else known[k]["told"]} for k, a in alerts.items()}
    temporary = STATE.with_suffix(".new")
    temporary.write_text(json.dumps(state))
    temporary.replace(STATE)


if __name__ == "__main__":
    main()
