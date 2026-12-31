# Backups and recovery

Backups run by themselves every 6 hours, encrypted with [restic](https://restic.net). A missed run starts when the computer is next on.

| What | How |
|---|---|
| Every CloudNativePG database | `pg_dump` |
| Forgejo: Git, packages, attachments | online SQLite copy first, then the files |
| RustFS objects and Valkey data | files |
| Kubernetes control plane | `k0s backup` plus `/etc/k0s` |
| `.secrets/`, `k0sctl.yaml` | files |

| Where | Protects against |
|---|---|
| `/var/backups/platform-lab` | mistakes and broken upgrades |
| the `COPY` folder on another drive | loss of the WSL disk image |

Neither protects against losing the computer. For that, set `COPY` to an external drive or a mounted network drive. Kept: the last 4 backups, 7 daily, 4 weekly and 6 monthly.

```bash
task backup-install COPY=/mnt/c/Users/<you>/platform-lab-backups   # or: task up COPY=...
task backup          # now
task backup-test     # restore the newest backup elsewhere and check it; also runs every Sunday
```

**Keep `.secrets/backup-password.txt` somewhere outside this computer.** Nothing can open the backups without it.

## Get files back

```bash
export RESTIC_REPOSITORY=/mnt/c/Users/<you>/platform-lab-backups
export RESTIC_PASSWORD_FILE=<path to backup-password.txt>
restic snapshots
restic restore latest --target /tmp/restored
```

Database dumps are in `var/lib/platform-backup/staging/`, named `<namespace>.<instance>.<database>.dump`; load one with `pg_restore --no-owner`. `volumes.json` in the same folder tells which volume belongs to which service.

## Restore everything

`task restore` brings back the databases, Git repositories, container images, files, and all passwords in Infisical, and connects your projects on Forgejo to Flux again.

**On a new machine** you need the folder with the backups and `backup-password.txt`:

```bash
git clone https://github.com/Adam-Al-Rahman/kubernetes-orchestration.git kubernetes-lab
cd kubernetes-lab
./up
task restore FROM=/path/to/platform-lab-backups PASSWORD_FILE=/path/to/backup-password.txt
```

**On the same machine**, to undo a mistake:

```bash
task backups                    # list them
task restore SNAPSHOT=<id>      # without SNAPSHOT: the newest
```

- Add `CHECK=1` to only test that a backup can be loaded here. That changes nothing.
- It replaces **all** data, asks before it does, and first backs up what it replaces. The applications are off for a few minutes.
- The backup is unpacked and its databases are loaded next to the current ones first. Until that has worked, nothing is replaced.
- If it stops later, solve what it says and run the command that it prints.
- The machine keeps its own certificates, Kubernetes keys and backup password. Run `task https-trust` on a new machine.
- Your projects' images only run on the same kind of processor. On another kind, run `task connect` and `task release` in the project's folder.
- Measurements and logs are not in the backup.

GitHub tests this for every change: it fills one machine with data and restores it on two other, empty ones.

## Applications are gone, but their volumes are not

Volumes are kept when an application is deleted. `kubectl get pv` then shows them as `Released`.

1. Pause Flux before it creates empty databases: set `spec.suspend: true` on `flux-system` and every layer (`kubectl patch ... --field-manager=flux`).
2. Copy `/var/openebs/local` somewhere else.
3. Remove `uid` and `resourceVersion` from `spec.claimRef` of each volume. It is then reserved for the claim with the same name.
4. Before a PostgreSQL cluster starts, create its claim `postgres-1` with `volumeName`, the labels `cnpg.io/cluster`, `cnpg.io/instanceName`, `cnpg.io/instanceRole: primary` and `cnpg.io/pvcRole: PG_DATA`, and the annotations `cnpg.io/nodeSerial: "1"` and `cnpg.io/pvcStatus: ready`. CloudNativePG adopts it.
5. Resume the layers in order. After `platform-secrets`, run `task infisical-setup`. Finish with `task verify`.
