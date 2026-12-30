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
task backup-install COPY=/mnt/c/Users/<you>/platform-lab-backups   # or: ./up --copy ...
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

## Restore order

1. Put `.secrets/` from the backup back into the project folder before anything else. A new cluster made with it uses the same encryption key, passwords and certificates.
2. Restore PostgreSQL and Valkey data before starting Infisical.
3. Run `task infisical-setup`. It refreshes the cluster credentials that Infisical uses. If the Infisical database was not restored, first delete `.secrets/infisical-admin-token`, which belongs to the lost database.
4. Restore the volumes of the applications, then let Flux continue.

Never generate a new encryption key to replace a lost key for existing etcd contents. A new key cannot decrypt old values.

This is manual work, and moving all data to another machine this way has not been tested as a whole. The weekly restore test proves that the backups themselves are complete and readable.

## Applications are gone, but their volumes are not

Volumes are kept when an application is deleted. `kubectl get pv` then shows them as `Released`.

1. Pause Flux before it creates empty databases: set `spec.suspend: true` on `flux-system` and every layer (`kubectl patch ... --field-manager=flux`).
2. Copy `/var/openebs/local` somewhere else.
3. Remove `uid` and `resourceVersion` from `spec.claimRef` of each volume. It is then reserved for the claim with the same name.
4. Before a PostgreSQL cluster starts, create its claim `postgres-1` with `volumeName`, the labels `cnpg.io/cluster`, `cnpg.io/instanceName`, `cnpg.io/instanceRole: primary` and `cnpg.io/pvcRole: PG_DATA`, and the annotations `cnpg.io/nodeSerial: "1"` and `cnpg.io/pvcStatus: ready`. CloudNativePG adopts it.
5. Resume the layers in order. After `platform-secrets`, run `task infisical-setup`. Finish with `task verify`.
