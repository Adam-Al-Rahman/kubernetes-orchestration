# Version and compatibility decisions

Checked on **29 December 2026**. Pins are deliberate, not unqualified `latest` tags.

| Layer | Selected version | Reason |
|---|---:|---|
| k0s / Kubernetes | `v1.36.8+k0s.0` | Latest observed 1.36 patch; k0s embeds Kubernetes 1.36.8. |
| CRI-O | `1.36.10` | Same Kubernetes minor line. klab installs and pins it. |
| Cilium | `1.20.6` | Latest active stable patch; Cilium's tested compatibility matrix includes Kubernetes 1.36. |
| OpenEBS | `4.6.2` | Current patch line; only LocalPV Hostpath is enabled. |
| Flux Operator chart | `0.65.0` | Current chart release. |
| Flux Instance chart | `0.65.0` | Current chart release. Flux distribution is restricted to `2.10.x`. |
| Infisical Standalone chart | `1.12.19` | Current chart; app image `v0.167.32`. |
| Infisical Secrets Operator | `0.11.23` | Current chart release. |
| Valkey | `9.2.2-alpine` | Includes December 2026 security fixes. |
| RustFS chart/image | `1.1.0` | Current chart and application version. |
| Forgejo chart | `17.3.5` | Current chart; image pinned to the current LTS `15.0.15-rootless`. |
| CloudNativePG chart | `0.30.0` | Current chart; operator `1.31.0` officially supports Kubernetes 1.35–1.37. |
| CloudNativePG PostgreSQL | `18.7-standard-trixie` | Used by both the Infisical and the application clusters. |
| RustFS CLI | `0.1.40` | Current release; creates buckets and keys. |
| KEDA chart/app | `2.21.2` | Current release; operator only. Checked 31 December 2026. |
| Forgejo runner | `13.3.0` | Current release; works with Forgejo 15. |
| BuildKit | `0.35.2-rootless` | Current release; builds images in build jobs. |
| Node.js image of build jobs | `24-trixie` | Current LTS on Debian, with Git and compilers. |
| Caddy | `2.11.9-alpine` | Current release; HTTPS gateway. |
| VictoriaMetrics, vmalert | `1.159.0` | Current release. |
| Alertmanager | `0.35.1` | Current release. |
| Grafana | `13.4.1` | Current release. |
| kube-state-metrics | `2.21.0` | Current release. |
| node-exporter | `1.13.1` | Current release. |
| NVIDIA device plugin | klab-managed | Published Helm chart/app `0.20.2`; klab pins `runtimeClassName: nvidia`, `nvidiaDriverRoot: /` and `deviceListStrategy: cdi-annotations`. |

## Why not Kubernetes 1.38?

Kubernetes 1.38 is newer, but this configuration chooses the latest patched 1.36 k0s release because Cilium 1.20.6's explicit end-to-end compatibility list is Kubernetes 1.33–1.36. A newer Kubernetes version outside that matrix is not automatically incompatible, but it is not the tested combination used here.

## Update policy

- Review security advisories and upstream compatibility before changing Kubernetes minor versions.
- Patch within the pinned minor line after testing.
- Do not blindly use floating `latest` image tags for databases or control-plane components.
- Review Helm chart schemas and render charts before merging version changes.
- Use Git commits for every deployment change; Flux is the desired-state owner after bootstrap.
