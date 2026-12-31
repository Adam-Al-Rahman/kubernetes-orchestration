# Setting the platform up by hand

`./up` does all of this for you. Follow this page instead to see what each step does and which file decides it. Run everything from this folder, in one terminal. Do not go on when a check fails.

The order is always the same: machine → passwords → cluster → Flux → applications → backups → test.

## 1. Tools

```bash
sudo apt-get install -y curl git jq tar openssl restic python3 openssh-server libnss-myhostname
klab --version && task --version
```

klab prepares machines, Task runs the commands in `Taskfile.yaml`. When one is missing, its download address and checksum are at the top of `up`.

**Read:** `Taskfile.yaml`. `task` lists every command.

## 2. Let klab log in to this machine

klab works over SSH, also on its own machine, so that adding a second machine works the same way.

```bash
ssh-keygen -t ed25519 -N '' -C "klab on $(uname -n)" -f ~/.ssh/kubernetes-lab
echo "from=\"127.0.0.1,::1\" $(cat ~/.ssh/kubernetes-lab.pub)" >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
```

`from=` makes the key useless from any other machine.

**Check:** both must work without asking for a password.

```bash
ssh -i ~/.ssh/kubernetes-lab -o BatchMode=yes -o StrictHostKeyChecking=accept-new 127.0.0.1 echo SSH works
sudo -n echo sudo works
```

## 3. First passwords and certificates

```bash
python3 -I scripts/secrets.py create
ls -l .secrets
```

| File in `.secrets/` | What it is for |
|---|---|
| `encryption-config.yaml` | The key that encrypts Kubernetes Secrets on disk |
| `infisical-recovery.txt` | First login, encryption key and database passwords of Infisical |
| `platform-ca.*` | Signs the certificates of the `*.platform.localhost` websites |
| `postgres-ca.*` | Signs PostgreSQL's certificate |
| `backup-password.txt` | Opens the backups; step 9 makes it when it does not exist |

These are the only secrets you keep yourself. Infisical makes and keeps all others. Git ignores this folder.

**Read:** `scripts/secrets.py`.

## 4. The cluster's configuration

```bash
mkdir -p .klab
klab --config k0sctl.yaml cluster init --template k0sctl.template.yaml --key ~/.ssh/kubernetes-lab
cp k0sctl.template.yaml .klab/k0sctl.template.yaml
diff k0sctl.template.yaml k0sctl.yaml
```

`diff` shows what belongs to your machine: its address, login and GPU. The copy in `.klab/` lets `./up` carry later changes of the template over.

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

## 5. Create the cluster

```bash
klab --config k0sctl.yaml cluster validate
klab --config k0sctl.yaml cluster bootstrap --dry-run
klab --config k0sctl.yaml cluster bootstrap --yes
```

The dry run shows what klab would change on the machine. The last command installs CRI-O and crun (they run containers), prepares the GPU, installs k0s, and waits for the network.

Then make `kubectl` available in this terminal, and record what was applied, so that `./up` can continue from here later:

```bash
export KUBECONFIG="$PWD/.klab/kubeconfig/platform-lab.yaml"
export PATH="$HOME/.local/share/klab/tools/kubectl/v1.36.8:$PATH"
cat k0sctl.yaml security/*.yaml | sha256sum | cut -d' ' -f1 > .klab/applied.sha256
```

**Check:** the node is `Ready`.

```bash
kubectl get nodes -o wide
kubectl get pods -A
```

## 6. Give the cluster its first secrets

```bash
python3 -I scripts/secrets.py load
bash scripts/install-build-profiles.sh
```

Flux has already started and waits for these. The second command allows image builds without root; see [builds.md](builds.md).

**Check:** `kubectl -n infisical get secrets` lists `infisical-secrets`, `infisical-postgres` and `infisical-valkey`.

## 7. Watch Flux install the platform

```bash
kubectl -n flux-system get kustomizations --watch
```

Flux downloads several GB. Each layer waits for the ones it needs, as written in `cluster/sync/kustomizations.yaml`:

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

It stops at `platform-secrets`: Infisical runs, but is still empty. Press Ctrl+C when `platform-core` says `True`.

**Read:** one folder for each layer you see appear. `network-policies.yaml` shows who may talk to whom.

## 8. Fill Infisical, then connect the build jobs

```bash
kubectl -n infisical rollout status deploy/infisical-infisical-standalone-infisical --timeout=10m
task infisical-setup
kubectl -n flux-system wait kustomization/platform-apps --for=condition=Ready --timeout=30m
task runner-setup
task reconcile
kubectl -n flux-system wait kustomization --all --for=condition=Ready --timeout=30m
```

`task infisical-setup` creates the admin, the project, a read-only login for the operator, and random passwords for every application. After it the other layers continue. `task runner-setup` gives KEDA and the build jobs their login to Forgejo.

**Check:** `task flux-status` says `True` everywhere.

**Read:** `scripts/infisical-setup.py` and `cluster/platform-secrets/infisical-operator.yaml`. Together they show the way of a password: Infisical → operator → Kubernetes Secret → application.

## 9. Websites, backups and alerts

```bash
task https-install
task https-trust
task backup-install COPY=/path/on/another/drive
task backup
task backup-test
task alerts-install   # only on WSL
```

`COPY` is a folder on another drive for the second copy. When it already holds backups, `.secrets/backup-password.txt` must be the password of those.

**Read:** `cluster/gateway/Caddyfile` (websites), `scripts/platform-backup.py` (what is saved), `cluster/monitoring/config/rules.yaml` (alerts).

## 10. Test everything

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
| You want the rest done for you | `./up` continues from any step after step 5 |
