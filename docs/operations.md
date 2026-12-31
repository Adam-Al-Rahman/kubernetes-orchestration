# Operations

## Initial setup

`./up` installs Task when it is missing and runs `task up`, which does all of this and skips what is done. Each step is also a task of its own, see [setting the platform up by hand](manual-setup.md):

1. It checks the machine, and installs missing packages and klab (`task machine`). It creates an SSH key with which klab logs in to this machine (`task ssh-key`).
2. `task secrets` makes `.secrets/`: the encryption key of Kubernetes, the first passwords of Infisical, and the certificate authorities of HTTPS and PostgreSQL.
3. `task config` lets klab make `k0sctl.yaml` from `k0sctl.template.yaml`. Later changes of the template are carried over to it, and what belongs to the machine stays.
4. `task cluster` lets klab prepare the machine and create the cluster. This is skipped when nothing changed.
5. The same task puts the first secrets into the cluster. It refuses when the cluster was made with other ones.
6. `task apps` waits while Flux deploys the layers. It also allows image builds without root on this machine, and `task runner-setup` lets build jobs log in to Forgejo. In between, `task infisical-setup` creates the Infisical admin, the project, a read-only identity for the Secrets Operator, and random passwords for all applications. Its admin token is saved in `.secrets/infisical-admin-token`.
7. `task services` opens the websites on this machine, installs the backups, on WSL also the Windows notifications, and makes and restores a first backup.
8. `task verify` tests everything.

`task dry-run` shows what klab would do to the machine, without changing it.

The application database is `app` in the PostgreSQL cluster `postgres`; its login is in the Secret `postgres-app` (namespace `postgres`):

```bash
kubectl -n postgres get secret postgres-app -o jsonpath='{.data.password}' | base64 -d
```

## Change something

1. Edit the files.
2. Run `task validate`. It checks every layer against the running cluster and refuses secrets.
3. Commit and push to `main`. Flux applies it within a minute or two; `task reconcile` starts it at once.
4. Run `task flux-status`, then `task verify`.

To undo a change, revert the commit and push. Changes to `k0sctl.template.yaml` and `security/` are applied with `task up`, not by Flux.

## Move to another repository or folder

Change `url` and `path` under `sync` in `k0sctl.template.yaml` in two separate steps, run `task up` after each, and wait until `task flux-status` shows the new revision in between. Run `task backup` first.

## Check that everything works

Run `task verify` after every change and every restart. It takes one to two minutes, and longer while another build runs. `PASS` was tested just now, `FAIL` is broken, and `GAP` is something still missing for production.

## The rebuild test

`.github/workflows/rebuild.yml` runs `./up` on empty GitHub machines, one with an Intel or AMD processor and one with ARM. Then it runs `./up` again, which must change nothing, changes the template, and tests `task stop` and `task start`. It also goes back to an earlier backup with `task restore`, and brings the data of that machine to other empty ones. It runs for every change of the platform, and every Monday, because packages and images from others change without a commit here. The GPU and the Windows notifications are the only parts it cannot test.

After it, every image that ran is scanned. The scan fails on a vulnerability that is critical or known to be used in attacks, and that a newer version fixes. Update that image, or accept the finding with a reason and an end date in `security/accepted-vulnerabilities.toml`.

Read a failed run on GitHub under Actions, Rebuild. GitHub turns the weekly run off after 60 days without a commit; it sends an e-mail first, and one click turns it on again.

Never run `tests/rebuild.sh` on your own computer: it takes the machine over.

## Turn the platform on and off

`task stop` stops everything: the dashboard, Kubernetes, the applications, and then the databases, which get time to close and are never forced. The data stays on disk. The container runtime (CRI-O) stays on without containers; do not stop it by hand, or the next start takes more than ten minutes. Backups and alerts are paused too, so run `task backup` first if you plan to leave it off.

`task start` starts it again and returns when the applications, Flux, the websites and monitoring all work.

On a new machine the platform starts by itself with the computer. To choose, use `enable` or `disable`:

```bash
sudo systemctl enable crio k0scontroller platform-https.socket platform-alerts.timer platform-backup.timer platform-restore-test.timer
```

`task up` keeps your choice. `task bootstrap` and `klab cluster apply` may turn automatic start on again.

## See the cluster in a browser

`task dashboard` starts [KubeGlass](https://kubeglass.com) at `http://localhost:8090`; `task dashboard-stop` ends it. It runs in a Podman container, can be reached only from this computer, and uses a login that can see everything except Secrets and change nothing.

## Websites

| Address | What | Login |
|---|---|---|
| `https://git.platform.localhost` | Forgejo: Git and container images | `task show-login APP=forgejo` |
| `https://secrets.platform.localhost` | Infisical | `task show-admin` |
| `https://storage.platform.localhost` | RustFS: files (S3) and its console | keys in Infisical under `/rustfs` |
| `https://grafana.platform.localhost` | Measurements and alerts | `task show-login APP=grafana` |

They work on this computer only, from Windows and from Linux. Run `task https-trust` once, so that browsers trust the certificates; Windows asks you to confirm.

The platform has its own certificate authority. It can only issue website certificates for `platform.localhost` names, so trusting it puts no other website at risk. Its key is in `.secrets/platform-ca.key`. Certificates renew by themselves. Firefox keeps its own list: allow `security.enterprise_roots.enabled` in `about:config`.

To add a website, add a block to `cluster/gateway/Caddyfile` and allow the connection in `cluster/platform-system/network-policies.yaml`, both ways.

## Monitoring and alerts

Open `https://grafana.platform.localhost`: the Platform dashboard is the start page. Measurements are kept for 30 days and are not backed up.

Alerts appear as Windows notifications on WSL; `task alerts` lists the active ones. A small timer outside Kubernetes shows them, so it also reports when the whole platform stops answering. The rules are in `cluster/monitoring/config/rules.yaml`: memory, disk, apps that are not running, restarts, failed deployments from Git, builds that do not start, databases, old backups, websites and certificates. Unsolved alerts are repeated every 12 hours.

To also get e-mail or chat messages, add a receiver to `cluster/monitoring/config/alertmanager.yaml`, keep its password in Infisical, and allow Alertmanager to reach that service in the network policies.

## Common commands

```bash
task validate
task dry-run
task up
task start
task stop
task status
task flux-status
task reconcile
task backup
```

The `task` commands find the kubectl and kubeconfig that klab manages. To run `kubectl` yourself, from this directory:

```bash
export KUBECONFIG="$PWD/.klab/kubeconfig/platform-lab.yaml"
export PATH="$HOME/.local/share/klab/tools/kubectl/v1.36.8:$PATH"
```

Local access helpers:

```bash
task alerts
task show-login APP=grafana   # or forgejo
task database                 # SQL editor (Harlequin) for the application database
task port-forward-forgejo-ssh
task port-forward-rustfs
task port-forward-postgres    # localhost:15432
```

Only one port-forward command runs in a terminal at a time. Use separate WSL terminals for simultaneous ports.

## The address of the machine

The cluster uses one fixed address, `privateAddress` in `k0sctl.yaml`. On WSL, check it after a restart:

```bash
hostname -I
```

If the address changed, change it in `k0sctl.yaml` in four places: `privateAddress`, `api.address`, its entry under `sans`, and Cilium's `k8sServiceHost`. Leave `ssh.address` at `127.0.0.1`. Do not edit SSH to the WSL LAN IP when klab runs inside the same distribution.

## Letting an application in

Every namespace refuses all traffic by default, in and out, except DNS (`cluster/platform-system/network-policies.yaml`). Label the application's namespace for what it needs:

```yaml
platform-lab/postgres-client: "true"   # shared PostgreSQL
platform-lab/s3-client: "true"         # RustFS
platform-lab/internet: "true"          # HTTPS to public addresses, not to this computer or your own network
```

When the application has several parts that talk to each other, also allow traffic inside its namespace:

```yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: same-namespace
  namespace: my-app
spec:
  endpointSelector: {}
  ingress:
    - fromEndpoints: [{}]
  egress:
    - toEndpoints: [{}]
```

PostgreSQL accepts TLS connections only.

To see what is being blocked:

```bash
kubectl -n kube-system exec ds/cilium -c cilium-agent -- hubble observe --verdict DROPPED --last 50
```

## Changing kubelet settings

Run `task up` after editing `workerProfiles` in `k0sctl.template.yaml`, then restart k0s once more with `sudo systemctl restart k0scontroller`. The kubelet reads its profile before k0s has stored the new one, so the first restart still uses the old values.

## Memory and swap on WSL

Windows decides how much memory WSL gets, in `C:\Users\<you>\.wslconfig`:

```ini
[wsl2]
networkingMode=mirrored
memory=9GB
swap=8GB
```

Changes need `wsl --shutdown` in Windows, which stops everything in WSL. Swap absorbs sudden peaks from other programs; containers never use it. Run `task verify` afterwards.

To start a Windows program, such as a notification, the WSL kernel needs unbroken pieces of 512 KB of free memory. Without them the call fails with `UtilAcceptVsock ... accept4 failed 110`, and `sudo dmesg` shows `page allocation failure: order:7`. `task alerts-install` therefore keeps 256 MB free (`/etc/sysctl.d/90-platform-wsl.conf`). A restart of WSL is not needed: the next try usually works.

## Troubleshooting

These run on the node over SSH and do not need a working Kubernetes API:

| Command | Use it when |
|---|---|
| `task logs` | Bootstrap fails or the API never becomes ready. The journal keeps the real error even after k0sctl resets the install. |
| `task node-logs NAME=cilium` | `kubectl logs` fails. `NAME` matches any part of the namespace, pod or container name. |
| `task cluster-net` | Pods cannot reach the node, API or DNS. Checks firewall, mount propagation, ports and Cilium. |
| `task firewall-check` | You changed the host firewall. |

## GPU

Windows supplies the WSL GPU driver. Do not install a Linux NVIDIA kernel driver inside WSL. klab installs/configures NVIDIA Container Toolkit for WSL JIT-CDI and manages the RuntimeClass/device plugin. Verify with:

```bash
kubectl get node -o jsonpath='{.items[0].status.allocatable.nvidia\.com/gpu}{"\n"}'
```

klab manages NVIDIA device-plugin chart/app `0.20.2` in the native k0s Helm extensions with `runtimeClassName: nvidia`, `nvidiaDriverRoot: /`, and `deviceListStrategy: cdi-annotations`. The CRI-O NVIDIA runtime handler is non-default; `crun` remains the default. For native Linux, klab generates `/etc/cdi/nvidia.yaml`; WSL2 uses NVIDIA Toolkit JIT-CDI in `mode=auto` and must not write a persistent CDI spec. Do not add a second device-plugin HelmRelease here; klab is the sole owner.
