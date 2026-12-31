#!/usr/bin/env python3
"""Encrypted backups of the whole platform, and automatic restore tests.

  platform-backup backup        databases, Git, objects, control plane, keys
  platform-backup restore-test  restore the newest backup elsewhere and check it

Runs as root from systemd timers; `task backup-install` installs it.
"""
import contextlib, datetime, fcntl, json, os, pathlib, platform, secrets, shutil, sqlite3, subprocess, sys, tempfile

CONFIG = json.loads(pathlib.Path("/etc/platform-backup/config.json").read_text())
STATE = pathlib.Path("/var/lib/platform-backup")
STAGING, STATUS = STATE / "staging", STATE / "status.json"
PASSWORD = "/etc/platform-backup/password"
KUBECTL = ("/usr/local/bin/k0s", "kubectl")


def run(*args, **kw):
    result = subprocess.run([str(a) for a in args], stderr=subprocess.PIPE, check=False, **kw)
    if result.returncode:
        raise RuntimeError(f"{args[0]} {args[1]}: {result.stderr.decode(errors='replace').strip()[-400:]}")
    return result.stdout


def output(*args, **kw):
    return run(*args, stdout=subprocess.PIPE, **kw).decode()


def restic(*args, repo=CONFIG["repository"], **kw):
    return output("restic", "-r", repo, "--password-file", PASSWORD, "--cache-dir", STATE / "cache", *args, **kw)


def ensure_repository(repo, *options):
    if not (pathlib.Path(repo) / "config").exists():
        pathlib.Path(repo).mkdir(parents=True, exist_ok=True)
        restic("init", *options, repo=repo)


def objects(*args):
    return json.loads(output(*KUBECTL, "get", *args, "-o", "json"))["items"]


def record(key, value):
    status = json.loads(STATUS.read_text()) if STATUS.exists() else {}
    status[key] = value
    temporary = STATUS.with_suffix(".new")
    temporary.write_text(json.dumps(status, indent=1))
    temporary.chmod(0o644)  # times and counts only
    temporary.replace(STATUS)
    write_metrics(status)


def write_metrics(status):
    """For node-exporter, so that a missing backup raises an alert."""
    folder = STATE / "metrics"
    folder.mkdir(exist_ok=True)
    folder.chmod(0o755)
    times = {kind: value["time"] if isinstance(value, dict) else value for kind, value in status.items()}
    temporary = folder / "backup.new"
    temporary.write_text("# TYPE platform_backup_last_success_seconds gauge\n" + "".join(
        f'platform_backup_last_success_seconds{{kind="{kind}"}} {datetime.datetime.fromisoformat(time).timestamp():.0f}\n'
        for kind, time in times.items()))
    temporary.chmod(0o644)
    temporary.replace(folder / "backup.prom")


def now():
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


def dump_databases():
    for cluster in objects("clusters.postgresql.cnpg.io", "-A"):
        namespace, primary = cluster["metadata"]["namespace"], cluster["status"]["currentPrimary"]
        inside = (*KUBECTL, "-n", namespace, "exec", primary, "-c", "postgres", "--")
        names = output(*inside, "psql", "-Atc",
                       "select datname from pg_database where not datistemplate and datname <> 'postgres'").split()
        if any(name.startswith("restore_old_") for name in names):
            raise RuntimeError("a restore stopped halfway; run it again first")
        for name in (n for n in names if not n.startswith("restore_new_")):
            with open(STAGING / f"{namespace}.{primary}.{name}.dump", "wb") as file:
                run(*inside, "pg_dump", "-Fc", name, stdout=file)


def volumes():
    paths = {}
    for volume in objects("persistentvolumes"):
        claim = volume["spec"].get("claimRef", {})
        if volume["status"]["phase"] == "Bound" and "local" in volume["spec"]:
            paths[f"{claim['namespace']}/{claim['name']}"] = pathlib.Path(volume["spec"]["local"]["path"])
    return paths


def missing_keys(folder):
    return [name for name in ("infisical-recovery.txt", "infisical-admin-token") if not (pathlib.Path(folder) / name).is_file()]


def connections():
    """How Flux reaches the projects that keep their code on Forgejo. Nothing on GitHub contains this."""
    found = []
    for kustomization in objects("kustomizations.kustomize.toolkit.fluxcd.io", "-A"):
        namespace, spec = kustomization["metadata"]["namespace"], kustomization["spec"]
        if namespace == "flux-system":
            continue
        sources = [s for s in objects("gitrepositories.source.toolkit.fluxcd.io", "-n", namespace)
                   if s["metadata"]["name"] == spec["sourceRef"]["name"]]
        logins = {s["spec"].get("secretRef", {}).get("name") for s in sources}
        found += [s for s in objects("secrets", "-n", namespace)
                  if s["metadata"]["name"] in logins or s["type"] == "kubernetes.io/dockerconfigjson"]
        found += [a for a in objects("serviceaccounts", "-n", namespace) if a["metadata"]["name"] == spec.get("serviceAccountName")]
        found += [r for r in objects("roles,rolebindings", "-n", namespace)
                  if "kustomize.toolkit.fluxcd.io/name" not in r["metadata"].get("labels", {})]
        found += [*sources, kustomization]
    for item in found:
        item["metadata"] = {k: item["metadata"][k] for k in ("name", "namespace")}
        item.pop("status", None)
        item.get("spec", {}).pop("suspend", None)
    unique = {(i["kind"], i["metadata"]["namespace"], i["metadata"]["name"]): i for i in found}
    used = {i["metadata"]["namespace"] for i in found}
    namespaces = [{"apiVersion": "v1", "kind": "Namespace", "metadata": {
        "name": n["metadata"]["name"], "labels": {k: v for k, v in n["metadata"].get("labels", {}).items()
                                                  if not k.startswith(("kubernetes.io/", "kustomize.toolkit.fluxcd.io/"))}}}
        for n in objects("namespaces") if n["metadata"]["name"] in used]
    return {"machine": platform.machine(), "namespaces": namespaces, "objects": list(unique.values())}


def backup():
    # restic only warns about a missing folder. Without the keys in this one, the passwords in the backup cannot be read.
    if missing := missing_keys(CONFIG["secrets"]):
        raise RuntimeError(f"{CONFIG['secrets']} lacks {', '.join(missing)}. A folder in /tmp cannot be backed up; "
                           "after moving the project, run: ./up")
    shutil.rmtree(STAGING, ignore_errors=True)
    STAGING.mkdir(mode=0o700, parents=True)
    try:
        dump_databases()
        paths = volumes()
        forgejo = paths["forgejo/gitea-shared-storage"]
        # Database first: it must never mention a repository the backup lacks.
        with contextlib.closing(sqlite3.connect(f"file:{forgejo}/forgejo.db?mode=ro", uri=True)) as source, \
                contextlib.closing(sqlite3.connect(STAGING / "forgejo.db")) as target:
            source.backup(target)
        run("/usr/local/bin/k0s", "backup", f"--save-path={STAGING}", stdout=subprocess.DEVNULL)
        (STAGING / "volumes.json").write_text(json.dumps({k: str(v) for k, v in paths.items()}))
        (STAGING / "connections.json").write_text(json.dumps(connections()))
        ensure_repository(CONFIG["repository"])
        restic("backup", "--quiet", "--tag", "platform", STAGING, forgejo, paths["rustfs/rustfs-data"],
               *(path for claim, path in paths.items() if claim.endswith("/data-valkey-0")), "/etc/k0s", CONFIG["secrets"],
               *(path for path in CONFIG.get("machine", []) if os.path.exists(path)),
               "--exclude", f"{forgejo}/forgejo.db*", "--exclude", f"{forgejo}/tmp", "--exclude", f"{forgejo}/indexers",
               "--exclude", f"{CONFIG['secrets']}/backups")
    finally:
        shutil.rmtree(STAGING, ignore_errors=True)
    keep = ("forget", "--quiet", "--prune", "--tag", "platform", "--group-by", "tags", "--keep-last", "4",
            "--keep-daily", "7", "--keep-weekly", "4", "--keep-monthly", "6")
    restic(*keep)
    record("backup", now())
    if copy := CONFIG.get("copy"):
        source = ("--from-repo", CONFIG["repository"], "--from-password-file", PASSWORD)
        # A missing drive must fail loudly, not become a folder on this disk.
        if not os.path.ismount(CONFIG["copy_mount"]):
            raise RuntimeError(f"{CONFIG['copy_mount']} is not mounted; the second copy was not made")
        ensure_repository(copy, *source, "--copy-chunker-params")
        restic("copy", "--quiet", *source, repo=copy)
        restic(*keep, repo=copy)
        record("copy", now())
    print("backup finished")


def restore_test():
    # Test the copy when there is one: it is what remains if this disk image is lost.
    repo = CONFIG.get("copy") or CONFIG["repository"]
    restic("check", "--read-data", repo=repo)
    with tempfile.TemporaryDirectory(dir=STATE) as directory:
        restic("restore", "latest", "--tag", "platform", "--target", directory, repo=repo)
        root = pathlib.Path(directory)
        keys = [p.parent for p in root.rglob("infisical-recovery.txt")]
        if len(keys) != 1 or missing_keys(keys[0]):
            raise RuntimeError("the keys of Infisical are missing")
        staging = root / STAGING.relative_to("/")
        forgejo = root / json.loads((staging / "volumes.json").read_text())["forgejo/gitea-shared-storage"].lstrip("/")
        with contextlib.closing(sqlite3.connect(staging / "forgejo.db")) as database:
            if database.execute("pragma integrity_check").fetchone() != ("ok",):
                raise RuntimeError("the Forgejo database is damaged")
            expected = database.execute("select lower(owner_name) || '/' || lower_name from repository").fetchall()
        for (name,) in expected:
            run("git", "-c", "safe.directory=*", "-C", forgejo / "git/gitea-repositories" / f"{name}.git", "fsck", "--full",
                stdout=subprocess.DEVNULL)
        if not list(staging.glob("k0s_backup_*.tar.gz")):
            raise RuntimeError("the control-plane backup is missing")
        dumps = sorted(staging.glob("*.dump"))
        tables = restore_databases(dumps)
    result = {"time": now(), "databases": len(dumps), "tables": tables, "repositories": len(expected)}
    record("restore_test", result)
    print("restore test passed:", json.dumps(result))


def restore_databases(dumps):
    """Restore every dump into a throwaway PostgreSQL server; return the table count."""
    image = objects("clusters.postgresql.cnpg.io", "-A")[0]["spec"]["imageName"]
    namespace, count = "restore-test-" + secrets.token_hex(3), 0
    pod = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "postgres", "namespace": namespace}, "spec": {
        "automountServiceAccountToken": False, "terminationGracePeriodSeconds": 0,
        "securityContext": {"runAsNonRoot": True, "runAsUser": 26, "runAsGroup": 26, "fsGroup": 26,
                            "seccompProfile": {"type": "RuntimeDefault"}},
        "volumes": [{"name": "data", "emptyDir": {}}],
        "containers": [{"name": "postgres", "image": image,
                        "command": ["sh", "-c", "initdb -D /data/pg -A trust >/dev/null && "
                                    "exec postgres -D /data/pg -k /data -c listen_addresses="],
                        "env": [{"name": "PGHOST", "value": "/data"}, {"name": "PGUSER", "value": "postgres"}],
                        "readinessProbe": {"exec": {"command": ["pg_isready", "-q"]}, "periodSeconds": 1},
                        "volumeMounts": [{"name": "data", "mountPath": "/data"}],
                        "resources": {"requests": {"memory": "128Mi"}, "limits": {"memory": "512Mi"}},
                        "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}}}]}}
    output(*KUBECTL, "create", "namespace", namespace)
    try:
        output(*KUBECTL, "apply", "-f", "-", input=json.dumps(pod).encode())
        output(*KUBECTL, "-n", namespace, "wait", "pod/postgres", "--for=condition=Ready", "--timeout=120s")
        inside = (*KUBECTL, "-n", namespace, "exec", "-i", "postgres", "--")
        for number, dump in enumerate(dumps):
            output(*inside, "createdb", f"t{number}")
            with open(dump, "rb") as file:
                output(*inside, "pg_restore", "--exit-on-error", "--no-owner", "--no-acl", "-d", f"t{number}", stdin=file)
            count += int(output(*inside, "psql", "-d", f"t{number}", "-Atc", "select count(*) from pg_tables "
                                "where schemaname not in ('pg_catalog', 'information_schema')"))
    finally:
        output(*KUBECTL, "delete", "namespace", namespace, "--wait=false")
    return count


if __name__ == "__main__":
    action = {"backup": backup, "restore-test": restore_test}.get(sys.argv[1] if len(sys.argv) == 2 else "")
    if not action:
        sys.exit(__doc__)
    os.umask(0o077)
    STATE.mkdir(exist_ok=True)
    STATE.chmod(0o755)  # status.json is readable; everything else in it is 0700
    with open("/run/platform-backup.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # one at a time
        action()
