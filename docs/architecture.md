# Architecture

## Bootstrap and ownership

- **klab** owns host discovery/provisioning, CRI-O, crun, NVIDIA Container Toolkit, k0sctl execution, kubeconfig handling and the NVIDIA runtime/device-plugin integration.
- **k0s** owns the control plane and the embedded etcd datastore.
- **Cilium** is the only CNI and kube-proxy replacement. Cluster-pool IPAM owns PodCIDR allocation; k0s's controller-manager CIDR allocator is disabled.
- **OpenEBS LocalPV Hostpath** supplies node-local persistent volumes. It is not replicated storage.
- **Sealed Secrets** encrypts bootstrap material in Git. **Infisical** becomes the source of truth for application credentials after its own bootstrap.
- **Flux Operator/Instance** install and continuously reconcile the GitOps tree.

## Ordered Flux layers

1. `platform-system`: namespaces, Helm repositories and sealed bootstrap Secrets.
2. `platform-operators`: the CloudNativePG operator and its CRDs.
3. `platform-data`: the CloudNativePG PostgreSQL cluster and Valkey used by Infisical.
4. `platform-core`: Infisical and its Kubernetes Secrets Operator.
5. `platform-secrets`: Kubernetes Auth and application Secret synchronisation.
6. `platform-apps`: RustFS, Forgejo and a CloudNativePG PostgreSQL cluster.

`platform-gateway` (HTTPS) and `platform-monitoring` need only the first layer, so they keep working while an application is broken. Grafana starts once Infisical has supplied its password.

A layer is only reconciled after its declared dependencies are healthy. This prevents application charts from racing their databases or credentials.

## Network exposure

All services are `ClusterIP`. Browsers use one way in, on this computer only:

`https://*.platform.localhost` → `127.0.0.1:443` (`platform-https.socket` on the node) → Caddy in `gateway` → the application

No application listens on the network. Databases are reachable with the port-forward tasks. Do not expose Infisical or PostgreSQL to the network. Traffic between services is denied unless `cluster/platform-system/network-policies.yaml` allows it.

## WSL-specific topology

The single node uses SSH loopback (`127.0.0.1`) while Kubernetes uses the current WSL interface address (`192.168.0.107`). WSL NAT addresses can change after a restart; `scripts/preflight-wsl.sh` fails closed if the configured address no longer exists.

VXLAN routing is selected to allow future workers on different subnets. It adds encapsulation overhead compared with native routing on a flat L2 network, but is the safer default for a WSL/NAT lab that may later add remote workers.

## Limits

This is one machine, not a highly available platform:

- etcd has one controller and no quorum redundancy.
- OpenEBS Hostpath data stays on the local WSL virtual disk; it is not replicated.
- Both CloudNativePG clusters (Infisical and applications), Valkey, Infisical, RustFS and Forgejo each run single-instance.
- WSL shutdown, Windows host failure, or loss of the WSL virtual disk affects the entire cluster.

For production, move the control plane to at least three independent failure domains, use replicated/network storage and a separately managed backup destination.
