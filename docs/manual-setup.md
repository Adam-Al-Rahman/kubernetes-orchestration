# Setting the platform up by hand

`task up` runs these eight steps one after another. Follow this page to run them yourself and see what each one does and which file decides it. Every step is a task; to see what it runs, find its name in `Taskfile.yaml`, or run it with `--dry`, for example `task --dry machine`.

Run everything from this folder. Do not go on when a step fails: solve what it says and run it again. Each step skips what is already done.

| Step | Command | Result |
|---|---|---|
| 1 | `task machine` | The programs are installed |
| 2 | `task ssh-key` | klab can log in |
| 3 | `task secrets` | `.secrets/` |
| 4 | `task config` | `k0sctl.yaml` |
| 5 | `task cluster` | An empty Kubernetes cluster with network, disks and Flux |
| 6 | `task apps` | All applications |
| 7 | `task services` | Websites, backups and alerts |
| 8 | `task verify` | Proof that it works |

The steps need Task itself. `./up` installs it on a new machine, but then runs all steps. To do only the first part, install Task from [its website](https://taskfile.dev/docs/installation).

## 1. The machine

```bash
task machine
```

Checks that systemd runs and that `sudo` works without a password. Then it installs the packages that are missing, and klab, the program that prepares machines for Kubernetes.

**Check:** `klab --version`

**Read:** `Taskfile.yaml` from the top to `machine`, then `scripts/machine.sh`. `preconditions` are what must be true before a task starts; `status` tells that its work is already done.

## 2. Let klab log in

```bash
task ssh-key
```

klab works over SSH, also on its own machine, so that adding a second machine works the same way. This makes the key `~/.ssh/kubernetes-lab`, or uses the one you made there, and allows it in `~/.ssh/authorized_keys`, only for connections from this machine. It stops when your SSH server accepts passwords.

**Check:** `ssh -i ~/.ssh/kubernetes-lab 127.0.0.1 echo it works`

**Read:** `scripts/ssh-key.sh`.

## 3. First passwords and certificates

```bash
task secrets
ls -l .secrets
```

| File in `.secrets/` | What it is for |
|---|---|
| `encryption-config.yaml` | The key that encrypts Kubernetes Secrets on disk |
| `infisical-recovery.txt` | First login, encryption key and database passwords of Infisical |
| `platform-ca.*` | Signs the certificates of the `*.platform.localhost` websites |
| `postgres-ca.*` | Signs PostgreSQL's certificate |
| `backup-password.txt` | Opens the backups; step 7 makes it when it does not exist |

These are the only secrets you keep yourself. Infisical makes and keeps all others. Git ignores this folder.

**Read:** `scripts/secrets.py`.

## 4. The cluster's configuration

```bash
task config
diff k0sctl.template.yaml k0sctl.yaml
```

`diff` shows what klab filled in for your machine: its address, login and GPU. Add `GPU=none` to leave the GPU out. When the template changes later, the same command carries the change over.

**Read:** `k0sctl.template.yaml`, the most important file. Its parts:

| Part | What it decides |
|---|---|
| `hosts` | The machines, their roles, and three files that are copied to them |
| `api.extraArgs` | Audit log, encryption of Secrets, default pod security |
| `controllerManager` | Cilium hands out pod addresses, not Kubernetes |
| `network` | `provider: custom` and no kube-proxy, because Cilium does both. The address ranges of pods and services |
| `workerProfiles` | Memory kept free for the system, no swap for containers, time for databases to stop |
| `extensions.helm.charts` | What must exist before Flux, in this order: Cilium (network), OpenEBS (disks), Flux |
| `flux-instance`, `sync` | The Git repository and folder that Flux follows |

The three copied files are `security/audit-policy.yaml`, `security/pod-security.yaml` and `.secrets/encryption-config.yaml`.

## 5. The cluster

```bash
task dry-run
task cluster
```

The dry run only shows what klab would change on the machine. `task cluster` does it: klab installs CRI-O and crun (they run containers), prepares the GPU, installs k0s, and waits for the network. Then the first secrets go into the cluster, where Flux waits for them.

**Check:** `task status` shows the node as `Ready`.

To use `kubectl` in a terminal:

```bash
export KUBECONFIG="$PWD/.klab/kubeconfig/platform-lab.yaml"
export PATH="$HOME/.local/share/klab/tools/kubectl/v1.36.8:$PATH"
```

## 6. The applications

```bash
task apps
```

Flux downloads several GB. To watch it, set `kubectl` up in a second terminal as in step 5, and run:

```bash
kubectl -n flux-system get kustomizations --watch
```

Each layer waits for the ones it needs, as written in `cluster/sync/kustomizations.yaml`:

| Layer | Folder in `cluster/` | What it installs |
|---|---|---|
| `platform-system` | `platform-system` | Namespaces, network rules, chart addresses, priorities |
| `platform-operators` | `platform-operators` | CloudNativePG and KEDA |
| `platform-data` | `platform-data` | PostgreSQL and Valkey for Infisical |
| `platform-core` | `platform-core` | Infisical and its operator |
| `platform-secrets` | `platform-secrets` | Copies passwords from Infisical to the applications |
| `platform-apps` | `apps` | Forgejo, RustFS and the application database |
| `platform-ci` | `ci` | Build jobs |
| `platform-gateway` | `gateway` | HTTPS (Caddy) |
| `platform-monitoring` | `monitoring` | VictoriaMetrics, alerts and Grafana |

In between, the task does what Flux cannot:

- It allows image builds without root on this machine (`security/image-builds.*`).
- When `platform-core` is ready, it fills Infisical, which is still empty: the admin, the project, a read-only login for the operator, and random passwords for every application. The other layers wait for this. Alone: `task infisical-setup`.
- When Forgejo runs, it gives KEDA and the build jobs their login. Alone: `task runner-setup`.

**Check:** `task flux-status` says `True` everywhere.

**Read:** one folder for each layer you see appear. `cluster/platform-system/network-policies.yaml` shows who may talk to whom. `scripts/infisical-setup.py` and `cluster/platform-secrets/infisical-operator.yaml` show the way of a password: Infisical → operator → Kubernetes Secret → application.

## 7. Websites, backups and alerts

```bash
task services COPY=/path/on/another/drive
task https-trust
```

`COPY` is a folder on another drive for the second copy of the backups. When it already holds backups, `.secrets/backup-password.txt` must be the password of those. The task runs `https-install`, `backup-install` and, on WSL, `alerts-install`, then makes a first backup and tests that it can be restored. `task https-trust` makes your browser trust the websites; Windows asks you to confirm.

**Read:** `cluster/gateway/Caddyfile` (websites), `scripts/platform-backup.py` (what is saved), `cluster/monitoring/config/rules.yaml` (alerts).

## 8. Test everything

```bash
task verify
```

**Read:** `scripts/verify.py`. Each check shows how one connection or restriction is meant to work.

Log in with `task show-admin` (Infisical) and `task show-login APP=forgejo` or `APP=grafana`. The addresses are in [operations.md](operations.md#websites).

Kubernetes now starts with the computer. To start it yourself with `task start` instead:

```bash
sudo systemctl disable k0scontroller crio platform-https.socket platform-alerts.timer platform-backup.timer platform-restore-test.timer
```

## When something goes wrong

| Problem | Command |
|---|---|
| The cluster does not start | `task logs` |
| A layer stays `False` | `task flux-status`, then `kubectl -n flux-system describe kustomization NAME` |
| A pod does not start | `kubectl -n NAMESPACE describe pod NAME` |
| You want the rest done for you | `task up` continues after any step |
