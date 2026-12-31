# Adding an application

The platform runs without any application. Each one is an extra part that can be added and removed without changing the others.

## Two ways

- **Its own private repository on Forgejo**, for your own code. A namespace, a `GitRepository` and a `Kustomization` with a service account that may change only that namespace are enough. Backups save this connection, and `task restore` brings it back.
- **A folder in `cluster/`** of this repository, for ready-made software. Add it as a layer to `cluster/sync/kustomizations.yaml` and to the list of layers of `apps` in `Taskfile.yaml`. This repository is public, so no private code belongs here.

## What it may need

| Need | Where |
|---|---|
| A namespace, `restricted` and closed by default | `cluster/platform-system/namespaces.yaml` |
| PostgreSQL | The label `platform-lab/postgres-client: "true"`. In `cluster/apps/postgres.yaml`: a role under `managed.roles`, a `Database`, and a `pg_hba` line that lets the role into that database only |
| Files | The label `platform-lab/s3-client: "true"`, and a RustFS key that opens only its own buckets |
| Public HTTPS addresses | The label `platform-lab/internet: "true"` |
| Passwords | Values in `scripts/infisical-setup.py`, and an `InfisicalStaticSecret` in `cluster/platform-secrets`. Run `task infisical-setup` before you push |
| Tests and images after every push | [Automatic builds](builds.md) |
| A website | A block in `cluster/gateway/Caddyfile`, and network rules from and to Caddy in `cluster/platform-system/network-policies.yaml` |
| A test | A check in `scripts/verify.py` |

PostgreSQL's certificate can be checked with `.secrets/postgres-ca.crt`; put it in a ConfigMap of the application.

The commit `8a5a388` in the history of this repository is a complete example.

## Removing it

Flux deletes what disappears from a folder. When a whole layer disappears, its applications keep running on purpose, so delete their namespace too. Databases, their roles, buckets and Infisical folders are always kept until you delete them. Run `task backup` first.
