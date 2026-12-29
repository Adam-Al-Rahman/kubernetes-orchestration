# Backups and recovery

Backups run by themselves every 6 hours, encrypted with [restic](https://restic.net). A missed run starts when the computer is next on.

| What | How |
|---|---|
| Every CloudNativePG database | `pg_dump` |
| Forgejo: Git, packages, attachments | online SQLite copy first, then the files |
| RustFS objects and Valkey data | files |
| Kubernetes control plane | `k0s backup` plus `/etc/k0s` |
| `.secrets/` | files |

| Where | Protects against |
|---|---|
| `/var/backups/platform-lab` | mistakes and broken upgrades |
| the `COPY` folder on another drive | loss of the WSL disk image |

Neither protects against losing the computer. For that, set `COPY` to an external drive or a mounted network drive. Kept: the last 4 backups, 7 daily, 4 weekly and 6 monthly.

```bash
task backup-install COPY=/mnt/c/Users/<you>/platform-lab-backups   # once, or to change the copy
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

1. Recreate the same cluster identity and restore the API-server encryption configuration before starting the API server.
2. Run `task restore-key` as soon as the Sealed Secrets controller is running, so that it can decrypt the SealedSecrets in Git.
3. Restore PostgreSQL and Valkey data before starting Infisical.
4. Restore Infisical encryption/auth material and verify its database connection.
5. Run `task infisical-setup`. It refreshes the cluster credentials that Infisical uses. If the Infisical database was not restored, first delete `.secrets/infisical-admin-token`, which belongs to the lost database.
6. Restore application PVC data and then reconcile Flux.

Never generate a new encryption key to replace a lost key for existing etcd contents. A new key cannot decrypt old values.
