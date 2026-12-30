# Kubernetes orchestration

A self-hosted platform on [k0s](https://k0sproject.io): Git and container images, secrets, PostgreSQL, S3 storage, HTTPS, monitoring and backups. Everything is described in this repository. [klab](https://github.com/Adam-Al-Rahman/klab) prepares the machines, and Flux keeps the cluster equal to the `main` branch.

Version 0.1.0 runs on one computer: Ubuntu 26.04 in WSL2 with an NVIDIA GPU. It is secured, monitored and backed up, but one computer is not high availability: when it stops, everything stops. See [the roadmap](docs/roadmap.md).

## What is inside

| Part | Software |
|---|---|
| Kubernetes | k0s 1.36.8, CRI-O 1.36, crun |
| Network | Cilium 1.20.6 without kube-proxy; every platform namespace is closed by default |
| Deployment from Git | Flux 2.10 |
| Secrets | Infisical, and Sealed Secrets for the first start |
| Databases | PostgreSQL 18.7 managed by CloudNativePG, Valkey 9.2 |
| Git, packages, container images | Forgejo 15 LTS |
| Files (S3) | RustFS 1.1 |
| Application backends | Convex, and everything [Medusa](docs/backends.md) needs |
| HTTPS | Caddy, with its own certificate authority limited to `platform.localhost` |
| Monitoring | VictoriaMetrics, Alertmanager, Grafana; alerts as Windows notifications |
| GPU | NVIDIA device plugin, managed by klab |
| Backups | restic, every 6 hours, with a weekly restore test |

Exact versions and the reasons for them are in [docs/versions.md](docs/versions.md).

```text
k0sctl.yaml   machines, Kubernetes settings, and what must exist before Flux
cluster/      everything Flux deploys, one folder per layer
security/     API server audit and pod security settings
scripts/      setup, backup and checks, started through `task`
tests/        builds the platform from nothing on GitHub, and scans its images
docs/         how it works and how to operate it
```

## Requirements

- Ubuntu 26.04 in WSL2 with systemd, and mirrored networking.
- [klab](https://github.com/Adam-Al-Rahman/klab) 0.1.1 or newer, [Task](https://taskfile.dev), `openssl`, `curl`, `ssh` and `git`. klab downloads its own `k0sctl` and `kubectl`.
- SSH to this computer with a key, and `sudo` without a password. Because of that `sudo`, turn SSH passwords off:

  ```bash
  echo 'PasswordAuthentication no' | sudo tee /etc/ssh/sshd_config.d/00-keys-only.conf
  sudo sshd -t && sudo systemctl reload ssh
  ```

To run your own copy, change these in `k0sctl.yaml`: the address `192.168.0.107`, the SSH user and key, and the repository that Flux reads. The three sealed files (`cluster/platform-system/bootstrap-secrets.yaml`, `cluster/gateway/ca.yaml` and `cluster/apps/postgres-ca.yaml`) can only be opened by the cluster they were made for: delete them together with `cluster/backends/postgres-ca.crt`, and steps 3 and 4 create yours.

## First start

Flux reads the `main` branch of the repository, so push your changes before each step that needs them.

```bash
# 1. Keys for this cluster. They stay in .secrets/, which Git ignores.
task security-material

# 2. Check everything, look at the plan, then create the cluster.
task validate
task dry-run
task bootstrap

# 3. Create and encrypt the first passwords. Commit and push the result.
task seal-bootstrap

# 4. Create the certificate authorities of HTTPS and PostgreSQL. Commit and push the results.
task https-authority
task postgres-authority

# 5. Let Flux continue, then set up Infisical, which supplies the other passwords.
task reconcile
task infisical-setup

# 6. Open the websites on this computer, show alerts, and start the backups.
task https-install
task https-trust
task alerts-install
task backup-install COPY=/mnt/c/Users/<you>/platform-lab-backups

# 7. Test every service, connection and restriction.
task verify
```

[docs/operations.md](docs/operations.md) explains each step. `task` lists all commands.

## Adding and removing machines

The machine needs SSH with a trusted host key and `sudo` without a password. klab finds out the rest, including whether it has a GPU.

```bash
klab --config k0sctl.yaml node add --role worker --host <SSH_ALIAS_OR_IP> --dry-run
klab --config k0sctl.yaml node add --role worker --host <SSH_ALIAS_OR_IP>
klab --config k0sctl.yaml node remove <HOSTNAME_OR_IP>
```

A GPU worker accepts only GPU containers unless you add `--shared`. GPU containers must set `runtimeClassName: nvidia`.

## Security

- No password is in Git. Committed secrets are encrypted for this cluster, and `task validate` refuses files that contain a value from `.secrets/`.
- Kubernetes Secrets are encrypted in etcd. The audit log records who did what, without secret contents.
- Every namespace, including new ones, refuses all traffic that no policy allows. Platform namespaces also enforce the `restricted` pod security level.
- Nothing is published to the network. The websites listen on `127.0.0.1` only.
- Images in the manifests are pinned by digest, charts by version.
- PostgreSQL accepts encrypted connections only, and lets each application into its own databases only.

Anyone can read this repository. If a secret is ever pushed, replace the secret; deleting the commit is not enough.
