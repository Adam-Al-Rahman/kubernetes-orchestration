# klab integration contract

This repository owns desired Kubernetes state. `klab` owns host lifecycle and NVIDIA runtime integration. Do not install the NVIDIA device plugin a second time through Flux.

## NVIDIA device plugin

klab owns the NVIDIA device-plugin Helm chart in the native k0s Helm extensions. The selected upstream chart and application version are both `0.20.2`. The official [v0.20.2 CDI guide](https://github.com/NVIDIA/k8s-device-plugin/blob/v0.20.2/docs/cdi.md) documents the `nvidia` RuntimeClass, driver root and CDI annotation strategy.

The managed values are:

```yaml
chart: nvidia-device-plugin
version: 0.20.2
values:
  image:
    tag: v0.20.2
  runtimeClassName: nvidia
  nvidiaDriverRoot: /
  deviceListStrategy: cdi-annotations
  failOnInitError: true
  nfd:
    enabled: false
  gfd:
    enabled: false
  affinity: {}
  nodeSelector:
    nvidia.com/gpu.present: "true"
  resources:
    requests:
      cpu: 10m
      memory: 64Mi
    limits:
      memory: 256Mi
```

The CRI-O NVIDIA runtime handler must be available but must not become the default runtime. `crun` remains the general default. GPU workloads use `runtimeClassName: nvidia`; the plugin uses `deviceListStrategy: cdi-annotations` to ask the CDI-enabled CRI-O runtime to inject allocated devices. Do not add unsupported `cdi.enabled` or `cdi.default` chart keys.

## Host integration

- Native Linux NVIDIA: require a working vendor driver and `nvidia-smi -L` before installing the NVIDIA Container Toolkit. Generate `/etc/cdi/nvidia.yaml` and maintain it through NVIDIA's CDI refresh service.
- WSL2 NVIDIA: use the Windows-provided driver. Require `/dev/dxg` and a working `nvidia-smi`. Never install a Linux kernel/display driver inside WSL. Toolkit runtime mode `auto` uses JIT-CDI, so klab must not write a persistent CDI YAML.
- CRI-O is configured with `cdi_spec_dirs = ["/etc/cdi", "/var/run/cdi"]` and the `nvidia` runtime handler. CDI is supported natively by CRI-O; do not add a fabricated `enable_cdi` key.
- klab labels NVIDIA nodes `nvidia.com/gpu.present=true` and selects the device-plugin DaemonSet onto those nodes. CPU-only nodes do not get NVIDIA packages, labels or plugin enablement.
- klab waits for the extended resource `nvidia.com/gpu` and then runs a short-lived one-GPU pod with `runtimeClassName: nvidia` and `nvidia-smi -L`. The pod is removed after the check.

The device plugin is not duplicated in Flux. Its lifecycle is owned by the native k0s Helm extension that klab maintains.

## k0sctl security files

The `files[].dst` field is the complete remote destination path. Use absolute destinations such as `/etc/k0s/audit-policy.yaml` and `/etc/k0s/encryption-config.yaml`; do not combine a basename `dst` with `dstDir` and expect k0sctl to join them. klab also enforces owner/mode after the controller account exists and prepares the audit-log directory referenced by `/var/log/k0s/audit.log`.

Updated for klab 0.1.0 on 2026-12-30. klab 0.1.0 is newer than the private 0.4 to 0.6 builds.
