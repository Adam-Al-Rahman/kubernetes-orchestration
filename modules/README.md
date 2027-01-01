# Modules

Each folder is one service that `klab` can turn on in `klab.yaml`. klab installs them through Flux from one exact commit of this repository, so a change here reaches a platform only when its klab (or `overrides.modules`) names the new commit.

| Module | What it is | Installed |
|---|---|---|
| `base` | Storage classes, priorities and the closed network | Always |
| `postgres` | PostgreSQL, run by CloudNativePG | `services: {postgres: on}` |
| `rustfs` | S3 storage | `services: {rustfs: on}` |
| `forgejo` | Git, issues and packages | `services: {forgejo: on}` |
| `monitoring` | Measurements, alerts and dashboards | `services: {monitoring: on}` |
| `infisical` | A place for the secrets of a team. Needs `postgres` | `services: {infisical: on}` |
| `builds` | Builds images when somebody pushes to Forgejo | `services: {forgejo: {domain: ..., builds: on}}` |
| `gateway` | HTTPS from the internet, with certificates and limits | When something has a `domain` |
| `database` | The database and the user of one application | For each entry of `apps` with `uses: [postgres]` |
| `app` | One application: its bucket, cache, network rules and scaling | For each entry of `apps` |

Rules for a module:

- It has everything of its service: namespace, network rules, and the service itself. It works without the other modules, except `base`; `infisical` also needs `postgres`.
- It names the passwords it needs in its first lines. klab makes them and puts them into the cluster; they are never in this repository.
- Images and charts have exact versions, and images a digest.
- Parts that must wait for each other are Flux Kustomizations in the module's `kustomization.yaml`.

The folder `cluster/` is the older setup that `./up` installs. It does not use these modules.
