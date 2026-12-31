# Automatic builds

A push to a repository on Forgejo can test code and build container images. KEDA asks Forgejo every 10 seconds whether build jobs wait, and starts one throwaway pod for each. Without jobs there are no pods.

## Use it

Put a file like this into the repository, for example as `.forgejo/workflows/build.yaml`:

```yaml
on:
  push:
    branches: [main]
jobs:
  build:
    runs-on: linux
    steps:
      - uses: actions/checkout@v4
      - run: npm ci && npm test
      - run: build-image my-team/my-app:${{ github.sha }}
        env:
          REGISTRY_USER: ${{ secrets.REGISTRY_USER }}
          REGISTRY_TOKEN: ${{ secrets.REGISTRY_TOKEN }}
```

`runs-on` must be `linux`. The result and the log are under Actions in the repository. The image is stored as `git.platform.localhost/my-team/my-app`.

To store images, a job needs a token, because Forgejo does not let its automatic token do that:

1. In Forgejo, make a user for builds that may write to the packages of that organization only.
2. As that user, make an access token with only the scope `package: write` (Settings, Applications).
3. In the repository or organization, add `REGISTRY_USER` and `REGISTRY_TOKEN` under Settings, Actions, Secrets.

## What a job has

- Debian with Git, Node.js 24, Python and compilers. A job is not root, so it cannot install packages with `apt`; do that in a Dockerfile, where `RUN apt-get install` works.
- `build-image OWNER/NAME:TAG [FOLDER] [options of buildctl build]` builds the Dockerfile in a folder and stores the image.
- At most one hour, 2 GiB of memory for the job and 2 GiB for the image build.
- `container:` and `services:` in a workflow do not work: there is no Docker.

Jobs run one at a time and others wait. More memory allows more: raise `maxReplicaCount` in `cluster/ci/runner.yaml`.

## Security

- Each job gets a new pod in a user namespace of its own, and nothing is kept afterwards. Its login to Forgejo works for that one job.
- A job reaches Forgejo and public addresses. It cannot reach the databases, Infisical, RustFS, Kubernetes, this computer or your network, and holds no Kubernetes login. `task verify` tests this with a real build.
- Images are built without root and without a privileged container. The builder may use a few more system calls than other containers, listed in `security/image-builds.json`; `task apps` installs that file.
- Whoever can push to a repository can run code in a job and use that repository's secrets.
- KEDA's token can read Forgejo's administration data but change nothing. KEDA has permissions in its own namespace and in `forgejo-runner` only.

## When a build does not start

`kubectl -n forgejo-runner get scaledjob,pods` shows what KEDA does. `task runner-setup` checks its login to Forgejo and makes a new one when needed. A job that stays on "waiting" usually has another `runs-on` than `linux`.

## Machines

`task up` prepares the machine it runs on. On another machine of the cluster, copy `security/image-builds.json` to `/var/lib/k0s/kubelet/seccomp/`, and with AppArmor also load `security/image-builds.apparmor`.
