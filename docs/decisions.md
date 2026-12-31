# Architecture decisions

"Accepted" is implemented. "Proposed" still has to be proven on the cluster.

## ADR-1: Linux masquerading instead of eBPF on WSL2 — Accepted

WSL2 mirrored networking returns replies only to ports 44620-48715. Cilium's eBPF masquerading keeps the pod's own port, so most internet connections timed out. `bpf.masquerade: false` lets WSL's netfilter rule remap ports; afterwards 60 of 60 test connections succeeded. Re-evaluate on native Linux.

## ADR-2: `klab` restores Cilium's host mark on WSL2 — Accepted

WSL sets packet mark `0x1` on all host traffic, so Cilium saw the host as `world` and NetworkPolicies blocked kubelet health checks. `klab-wsl-mark.service` restores the mark for packets entering `cilium_host`. It also protects WSL's loopback routing: Cilium deletes one of WSL's local rules at every start, which cut off `127.0.0.1` (SSH, etcd and the API) after a few restarts. Limit: Cilium L7-proxy traffic to pods is also seen as `host`, so do not rely on L7 policies on a WSL node.

## ADR-3: CloudNativePG for every PostgreSQL database — Accepted

Infisical's hand-written StatefulSet had no backup path and duplicated the operator. It is now a CloudNativePG cluster. Changed before the first deployment, so no data was migrated.

## ADR-4: Forgejo's registry instead of a separate one — Proposed

Fewer services to run. Revisit if retention or replication needs outgrow it.

## ADR-5: One Kubernetes Job per CI job — Accepted

KEDA starts a Job for each queued Forgejo job. Its init container registers a runner with `--ephemeral`; the main container runs `forgejo-runner one-job` and never sees the registration token. Forgejo removes the runner after one job. KEDA's documented example shares one runner between all jobs instead, which would give every job a lasting login.

Forgejo's HTTP API can also make such runners, but needs a token that may change everything (`write:admin`). The registration token can only add runners. `forgejo-runner register` is marked as deprecated; when it disappears, this has to change.

Images are built by rootless BuildKit in the pod's own user namespace, with BuildKit's process sandbox on. The namespace enforces the `baseline` level, because `newuidmap` needs privilege escalation inside that user namespace. The container runtime's default system call filter blocks rootless builders. `security/image-builds.json` is the filter of containers/common (Podman, Apache-2.0) plus `sethostname`; without it the namespace would have to allow privileged pods.

Only KEDA's operator is installed. Its metrics server and webhooks serve the scaling of Deployments, which nothing uses yet.

## ADR-6: Vespa waits for another node — Proposed

It would take most of this node's free memory and starve the core platform.

## ADR-7: Platform namespaces are closed by default — Accepted

Each platform namespace enforces the `restricted` Pod Security level and denies all traffic except listed paths. Infisical, its database and Valkey have no internet access. This matters because Infisical must be allowed to call internal addresses to use Kubernetes Auth. k0s sends API-server webhook calls through its konnectivity agent, so webhook rules must allow that agent rather than `kube-apiserver`.

## ADR-8: secretbox for Secrets in etcd — Accepted

Kubernetes advises against AES-GCM without automatic key rotation. All Secrets were rewritten with secretbox and the old key was removed.

## ADR-9: Infisical is set up by a script, not by hand — Accepted

`scripts/infisical-setup.py` uses Infisical's public API. The chart's bootstrap job runs only if the very first install succeeds, and it stores an admin token in the cluster; the script keeps that token in `.secrets/`.

## ADR-10: Volumes are kept when a claim is deleted — Accepted

Stateful services use `openebs-hostpath-retain`. Removing a release by mistake keeps its data, but unused volumes must be deleted by hand.

## ADR-11: restic on the node for all backups — Accepted

One small tool covers databases, files and the control plane, encrypts everything, and can write to any drive. CloudNativePG's Barman plugin would add point-in-time recovery, but it needs cert-manager and an object store; RustFS is on the same disk, so it would not protect more. Revisit when there is an object store on another machine.

## ADR-12: public Git source — Accepted

Flux reads the public `kubernetes-orchestration` repository over HTTPS, so it needs no key. Everything committed there is visible to anyone: passwords may only be stored in Infisical, never in Git.

## ADR-13: Caddy as the HTTPS gateway — Accepted

One small pod terminates TLS and issues its own certificates, so cert-manager and an ingress controller with access to all Secrets are not needed. The routes are one file in Git. The certificate authority is limited to `platform.localhost`, a name that every browser resolves to this computer. A socket on the node forwards `127.0.0.1:443`, because Cilium publishes loopback ports only to programs on the node and not to Windows. Revisit, with the Gateway API, when teams need to publish their own routes or when there is a public domain.

## ADR-14: VictoriaMetrics instead of the Prometheus stack — Accepted

Memory is the limit here. VictoriaMetrics reads the same configuration and query language as Prometheus and needs less memory. Plain manifests replace the operator and its many CRDs. Only the measurements that a rule or the dashboard uses are kept. Central logs and traces wait for more memory.

## ADR-15: alerts are shown by the node — Accepted

A systemd timer reads Alertmanager and shows Windows notifications. It needs no account or outside service, and works when Kubernetes does not. It cannot report that the computer itself is off; that needs a second place outside it.

## ADR-16: removing a layer does not remove its applications — Accepted

On 30 December 2026 Flux was pointed at this repository and at a new folder in one step. It still held the old repository, which had an outdated folder of the same name, applied that, and deleted all layers with their applications and databases. The volumes were kept (ADR-10) and everything was restored from them; only the measurements were lost. Every layer now has `deletionPolicy: Orphan`. To remove a layer on purpose, first empty its folder, then remove its entry.

## ADR-17: nothing in Git belongs to one machine — Accepted

Until 30 December 2026, Git held this computer's address and secrets that only its own cluster could decrypt (Sealed Secrets). Another machine needed its own commits, and two machines could not use the same repository. Now `./up` makes the secrets on the machine and gives them to the cluster directly, klab fills in the machine's address, and Sealed Secrets is gone. The price: a rebuilt cluster needs `.secrets/` from a backup to read its old data. That was already true for the encryption key.
