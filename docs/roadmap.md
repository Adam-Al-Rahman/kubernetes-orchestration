# Status and roadmap

Updated on 31 December 2026.

## Running and tested

`task verify` tests all of this: k0s, CRI-O, Cilium and the GPU; Flux; Infisical and its secret delivery; PostgreSQL and Valkey; Forgejo with Git and container images; build jobs on Forgejo with KEDA; RustFS; HTTPS; monitoring and alerts; network isolation; backups and restore tests.

WSL was also restarted once, and all services came back. HTTPS and monitoring were added after that.

GitHub builds the whole platform from nothing with `./up`, on Intel/AMD and ARM machines, for every change and every week, see [operations.md](operations.md#the-rebuild-test).

## Not tested

- HTTPS and monitoring after a restart of WSL. `task stop` and `task start` are tested.
- Rebuilding the control plane from its backup, or restoring onto a machine with another version of the platform.
- `./up` on other Linux distributions than Ubuntu. klab's own tests do cover preparing Debian, Fedora, openSUSE and Arch.
- `./up` on a new machine with a GPU.
- More than one machine in this cluster.

## Missing for full production

| Gap | What it needs |
|---|---|
| High availability | Three machines, replicated storage, and more copies of each service |
| Protection against losing the computer | A backup copy outside it |
| Restoring a database to any moment | Object storage on another machine, see ADR-11 |
| Alerts when the computer is off or you are away | A receiver outside this computer |
| Central logs and traces | More memory |
| Scanning and signing the images that build jobs make | A step in the workflow |
| Staging, production and promotion between them | A second environment |
| Access for other people | A real domain name |

## Capacity

One node with 16 threads, an RTX 3050 (4 GiB) and about 9 GiB of memory for WSL. Memory is the limit. Vespa needs about 4 GiB and waits for another machine.

## Planned applications

| Component | Licence and hosting | Consequence |
|---|---|---|
| Infisical | Open core; code under `ee/` has its own licence | Use only the free features |
| MedusaJS | MIT, except enterprise code under `ENTERPRISE-LICENSE.md` | Use only the MIT features. Was tried and removed |
| Convex | Self-hosted container or binary with PostgreSQL and S3; FSL-1.1-Apache-2.0, so no competing service | No official Kubernetes chart found; we maintain the manifests. Was tried and removed |
| Vespa | The engine is Apache-2.0; its Kubernetes operator is commercial | Run the open-source container in our own StatefulSet |
| Strands Agents | Apache-2.0 library | An ordinary app; the model provider may be external |
| A2UI | Apache-2.0, before version 1.0 | An ordinary web frontend; expect breaking changes |
| Expo for Android | `expo prebuild` and Gradle need no Expo account; `eas build --local` does | Use prebuild and Gradle in CI |
| Expo for iOS | Needs Xcode, which only runs on macOS | External: a Mac |
| Expo updates | Open protocol; Expo's own server is a reference demo | Decide when an app needs it |

These stay outside by design: Cashfree (needs a public HTTPS address for its webhooks), the Apple and Google stores, a Mac for iOS builds, public DNS, a backup target elsewhere, and the public Git repository until Flux reads from Forgejo.
