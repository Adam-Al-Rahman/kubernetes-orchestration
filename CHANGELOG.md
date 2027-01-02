# Changelog

This project follows [semantic versioning](https://semver.org).

## Unreleased

- **This repository now holds only the modules that [klab](https://github.com/Adam-Al-Rahman/klab) installs.** The older setup (`./up`, the Taskfile, `cluster/`, its scripts and its backups) is removed, because `klab.yaml` and `klab up` replace it. It stays in the history: the last commit with it is `9ab3b84`.
- Every change runs klab's tests on a real cluster with the changed modules, on Intel/AMD and ARM, and scans the images for known vulnerabilities. The scan also runs every Monday.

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
