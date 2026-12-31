# Kubernetes orchestration

A self-hosted platform on [k0s](https://k0sproject.io): Git and container images, secrets, PostgreSQL, S3 storage, HTTPS, monitoring and backups. Everything is described in this repository. [klab](https://github.com/Adam-Al-Rahman/klab) prepares the machines, and Flux keeps the cluster equal to the `main` branch.

One command builds it on any suitable Linux machine; nothing in this repository belongs to one computer. It is secured, monitored and backed up, but one computer is not high availability: when it stops, everything stops. See [the roadmap](docs/roadmap.md).

## What is inside

| Part | Software |
|---|---|
| Kubernetes | k0s 1.36.8, CRI-O 1.36, crun |
| Network | Cilium 1.20.6 without kube-proxy; every platform namespace is closed by default |
| Deployment from Git | Flux 2.10 |
| Secrets | Infisical |
| Databases | PostgreSQL 18.7 managed by CloudNativePG, Valkey 9.2 |
| Git, packages, container images | Forgejo 15 LTS |
| Automatic builds | Forgejo Actions, started by KEDA; images by rootless BuildKit |
| Files (S3) | RustFS 1.1 |
| HTTPS | Caddy, with its own certificate authority limited to `platform.localhost` |
| Monitoring | VictoriaMetrics, Alertmanager, Grafana; alerts as Windows notifications |
| GPU | NVIDIA device plugin, managed by klab |
| Backups | restic, every 6 hours, with a weekly restore test |

Exact versions and the reasons for them are in [docs/versions.md](docs/versions.md).

```text
up                    installs Task on a new machine, then runs `task up`
Taskfile.yaml         every command, and the steps that build the platform
k0sctl.template.yaml  Kubernetes settings, and what must exist before Flux
cluster/      everything Flux deploys, one folder per layer
security/     API server audit and pod security settings
scripts/      setup, backup and checks, started through `task`
tests/        builds the platform from nothing on GitHub, and scans its images
docs/         how it works and how to operate it
```

## Build it on a machine

It needs Linux with systemd on x86_64 or ARM (aarch64), 4 processors, 8 GB of memory and 40 GB of free disk. WSL2 works too. Your user needs `sudo` without a password. An NVIDIA GPU is used when its driver works.

```bash
git clone https://github.com/Adam-Al-Rahman/kubernetes-orchestration.git
cd kubernetes-orchestration
./up
```

`./up` only makes sure that Task is there, and then runs `task up`. That installs what is missing, finds the machine's address and GPU, makes passwords and certificates, creates the cluster, lets Flux deploy everything, starts the backups, and tests the result. If it stops, solve what it says and run it again: it continues. Add `COPY=/path/on/another/drive` to keep a second copy of the backups there.

Afterwards:

```bash
task https-trust   # once, so that browsers trust the platform's websites
task verify        # test every service, connection and restriction
task stop          # turn everything off; task start turns it on
task up            # after a `git pull`: apply the changes that Flux does not
```

To do each step yourself and learn what it does, follow [setting the platform up by hand](docs/manual-setup.md).

`task` lists all commands. Three things exist only on the machine and are not in Git: `.secrets/` (keep a copy in a safe place), `k0sctl.yaml` (made from the template) and `.klab/`.

A new machine starts empty. To bring your data to it, take a backup and its password from the old one:

```bash
task restore FROM=/path/to/platform-lab-backups PASSWORD_FILE=/path/to/backup-password.txt
```

To build code on Forgejo automatically, see [automatic builds](docs/builds.md).

More in [backups and recovery](docs/backups-and-recovery.md).

To change the platform itself, fork this repository, put its address in `k0sctl.template.yaml` (`sync.url`), and let Flux read your fork.

The address of the machine must not change. If your router or cloud gives it out by DHCP, reserve it there; `task up` warns about this.

## Adding and removing machines

The machine needs SSH with a trusted host key and `sudo` without a password. klab finds out the rest, including whether it has a GPU.

```bash
klab --config k0sctl.yaml node add --role worker --host <SSH_ALIAS_OR_IP> --dry-run
klab --config k0sctl.yaml node add --role worker --host <SSH_ALIAS_OR_IP>
klab --config k0sctl.yaml node remove <HOSTNAME_OR_IP>
```

A GPU worker accepts only GPU containers unless you add `--shared`. GPU containers must set `runtimeClassName: nvidia`.

## Security

- No password is in Git, not even an encrypted one. Each machine makes its own in `.secrets/`, and `task validate` refuses files that contain a value from `.secrets/`.
- Kubernetes Secrets are encrypted in etcd. The audit log records who did what, without secret contents.
- Every namespace, including new ones, refuses all traffic that no policy allows. Platform namespaces also enforce the `restricted` pod security level; build jobs, which make images without root, and the hardware monitor are the exceptions.
- Nothing is published to the network. The websites listen on `127.0.0.1` only.
- Images in the manifests are pinned by digest, charts by version.
- PostgreSQL accepts encrypted connections only, and lets each application into its own databases only.

Anyone can read this repository. If a secret is ever pushed, replace the secret; deleting the commit is not enough.
