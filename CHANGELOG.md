# Changelog

This project follows [semantic versioning](https://semver.org).

## Unreleased

- `task start` and `task stop` turn the whole platform on and off. Databases stop last and are never forced.
- New namespaces are closed by default too. Label a namespace `platform-lab/internet: "true"` to let it reach public HTTPS addresses.
- Convex, with its data in PostgreSQL and its files in RustFS, and the databases, Valkey and storage for Medusa. See `docs/backends.md`.
- Each application has its own database role and storage key, which open nothing else. PostgreSQL has a long-lived certificate authority that applications can check (`task postgres-authority`).
- The application database may use 2 processors instead of half of one.
- The first start works without waiting by hand: `validate`, `seal-bootstrap` and `reconcile` no longer fail while a new cluster is still being built.
- Images can be pulled from Forgejo (`task https-install` installs its certificate).
- Every change on `main`, and every Monday, GitHub builds the platform from nothing on an empty machine, tests it, restores its backup, and scans every image for known vulnerabilities. See `docs/operations.md`.
- `task verify` also checks that SSH refuses passwords, and that a new application cannot reach the internet or this computer.

## 0.1.0 - 2026-12-30

First release in this repository.

- k0s 1.36.8 with Cilium, CRI-O and NVIDIA GPU support, prepared by klab 0.1.0.
- Flux deploys eight layers: base, operators, databases, Infisical, secrets, applications, HTTPS and monitoring.
- Forgejo, RustFS, PostgreSQL and Infisical, closed by default and reachable over HTTPS on this computer.
- Removing a layer keeps its applications and databases running.
- Encrypted backups every 6 hours, a second copy on another drive, and a weekly restore test.
- `task validate` checks every layer against the cluster, image digests, scripts, and that no secret would be published. It no longer creates an encryption key.
- `task verify` tests every service, its connections and its restrictions.
- The node's address and login are read from `k0sctl.yaml` instead of being repeated in scripts.
- `task port-forward-postgres` uses port 15432, so it works next to a PostgreSQL server on the same computer.
