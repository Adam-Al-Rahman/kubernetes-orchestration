# Kubernetes orchestration

The services that [klab](https://github.com/Adam-Al-Rahman/klab) installs on a Kubernetes cluster: PostgreSQL, S3 storage, Forgejo, monitoring, Infisical, public HTTPS, image builds, and the frame around your own applications.

**You do not need to download this repository.** Install klab, describe your platform in `klab.yaml`, and run `klab up`. It tells Flux in the cluster to read the modules it needs from here.

```text
modules/   one folder per service, see modules/README.md
tests/     the scan for known vulnerabilities, and the ones accepted for now
```

## How a change reaches a platform

1. Every klab release names one exact commit of this repository, so a change here changes no running platform.
2. Each pull request builds klab with the changed modules and runs klab's tests on real clusters, on Intel/AMD and ARM.
3. After the merge, put the new commit into `MODULES` in klab's `src/services.rs` and release klab. `klab upgrade` then moves a platform to it.

Keep this repository public and never rewrite the history of `main`: platforms read their modules from it.

## Security

- There are no passwords here. klab makes them on your computer in `~/.klab-secrets/` and puts them into the cluster.
- Every namespace refuses all traffic that no rule allows, and images and charts have exact versions.
- This repository is public, so private code and addresses do not belong here.
