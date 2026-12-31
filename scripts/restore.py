#!/usr/bin/env python3
"""Replace all data of this platform by a backup.

  --from FOLDER         the backup (default: this machine's own)
  --password-file FILE  its password (default: this machine's own)
  --snapshot ID         which one (default: the newest)
  --check               test that the backup can be loaded here, and change nothing
  --yes                 do not ask
  --without-backup      do not first back up what is replaced, for a platform too broken for that

First the backup is unpacked and its databases are loaded next to the current ones. Until
that has worked, nothing is replaced. After a failure it is safe to run again.

It brings back the databases, Git, images, files and all passwords in Infisical. The machine
keeps its own certificates and Kubernetes keys. Runs as root through `task restore`.
"""
import argparse, base64, contextlib, fcntl, importlib.util, json, os, pathlib, shutil, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("platform_backup", ROOT / "scripts/platform-backup.py")
b = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(b)

WORK = b.STATE / "restore"
SECRETS = pathlib.Path(b.CONFIG["secrets"])
MARK, COPIES = "platform-lab/suspended-by-restore", "platform-lab/replicas-before-restore"
OPERATOR = "infisical-operator"
FLUX = ("kustomizations.kustomize.toolkit.fluxcd.io", "helmreleases.helm.toolkit.fluxcd.io")
NEW, OLD = "restore_new_", "restore_old_"
# What came with the backup and must fit its data. All other first secrets stay those of this machine.
CARRIED = ("INFISICAL_ENCRYPTION_KEY", "INFISICAL_AUTH_SECRET", "INFISICAL_ADMIN_EMAIL", "INFISICAL_ADMIN_PASSWORD")


def step(text):
    print(f"\n=== {text}", flush=True)


def kubectl(*args, stdin=None):
    return b.output(*b.KUBECTL, *args, **({"input": stdin.encode()} if stdin is not None else {}))


def patch(kind, namespace, name, change):
    kubectl("-n", namespace, "patch", kind, name, "--type=merge", "-p", json.dumps(change))


def wait_for(what, ready, seconds=300):
    end = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > end:
            raise RuntimeError(f"{what}: not ready after {seconds} seconds")
        time.sleep(2)


def values(path):
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def sql(where, text, database="postgres"):
    """Runs statements one by one; stops at the first error. The text goes through stdin, so passwords stay out of the process list."""
    namespace, pod = where
    return kubectl("-n", namespace, "exec", "-i", pod, "-c", "postgres", "--", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-d", database, stdin=text)


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def literal(text):
    return "'" + text.replace("'", "''") + "'"


# --- before anything is replaced ---------------------------------------------------------------

def unpack(options):
    source = ("--password-file", options.password_file, "--no-lock")

    def restic(*args):
        return b.output("restic", "-r", options.source, *source, "--cache-dir", b.STATE / "cache", *args)
    found = json.loads(restic("snapshots", "--json", "--tag", "platform", *([options.snapshot] if options.snapshot else [])))
    if not found:
        raise RuntimeError(f"no backup of a platform in {options.source}")
    snapshot = max(found, key=lambda s: s["time"])
    size = json.loads(restic("stats", "--json", "--mode", "restore-size", snapshot["id"]))["total_size"]
    # Unpacked files, and the databases twice for a moment.
    if shutil.disk_usage(b.STATE).free < 3 * size + 2 * 1024 ** 3:
        raise RuntimeError(f"not enough free space: the backup needs {3 * size / 1024 ** 3 + 2:.0f} GB for a moment")
    print(f"backup {snapshot['short_id']} of {snapshot['time'][:16].replace('T', ' ')}, made on {snapshot['hostname']}, {size / 1024 ** 2:.0f} MB")
    restic("restore", snapshot["id"], "--target", WORK)
    staging = WORK / b.STAGING.relative_to("/")
    recovery = [p for p in snapshot["paths"] if (WORK / p.lstrip("/") / "infisical-recovery.txt").is_file()]
    if not (staging / "volumes.json").exists() or not list(staging.glob("*.dump")) or len(recovery) != 1:
        raise RuntimeError("this backup is not complete; choose another one with SNAPSHOT=")
    return snapshot, staging, WORK / recovery[0].lstrip("/")


def find_databases(staging):
    clusters = {(c["metadata"]["namespace"], c["metadata"]["name"]): c["status"]["currentPrimary"]
                for c in b.objects("clusters.postgresql.cnpg.io", "-A")}
    found = []
    for dump in sorted(staging.glob("*.dump")):
        namespace, pod, name = dump.name.removesuffix(".dump").split(".", 2)
        primary = clusters.get((namespace, pod.rsplit("-", 1)[0]))
        if not primary:
            raise RuntimeError(f"the backup has the database {namespace}/{name}, but this platform has no PostgreSQL for it")
        found.append(((namespace, primary), name, dump))
    return found


def repair_databases(databases):
    """After a restore that stopped halfway, every database gets its own name back."""
    for where, name, _ in databases:
        names = sql(where, "select datname from pg_database").split()
        if name not in names and OLD + name in names:
            sql(where, f"alter database {quote(OLD + name)} rename to {quote(name)}")
            names.append(name)
        if name in names:
            sql(where, f"alter database {quote(name)} with allow_connections true;\ndrop database if exists {quote(OLD + name)} with (force);")


def load_databases(databases):
    """Next to the current ones, under another name."""
    for where, name, dump in databases:
        new = NEW + name
        owner = sql(where, f"select pg_get_userbyid(datdba) from pg_database where datname = {literal(name)}").strip()
        if not owner:
            print(f"  {name} does not exist here yet; it will belong to the PostgreSQL administrator")
        sql(where, f"drop database if exists {quote(new)} with (force);\ncreate database {quote(new)} owner {quote(owner or 'postgres')} template template0;")
        with open(dump, "rb") as file:
            b.output(*b.KUBECTL, "-n", where[0], "exec", "-i", where[1], "-c", "postgres", "--", "pg_restore", "--exit-on-error",
                     *(() if owner else ("--no-owner", "--no-acl")), "-d", new, stdin=file)
        # The same rights on the database itself as now; a dump does not contain them.
        sql(where, f"""select format('revoke all on database %I from public', {literal(new)}) from pg_database
where datname = {literal(name)} and datacl is not null
\\gexec
select format('grant %s on database %I to %s', a.privilege_type, {literal(new)},
              case a.grantee when 0 then 'public' else quote_ident(pg_get_userbyid(a.grantee)) end)
from pg_database, aclexplode(datacl) a where datname = {literal(name)}
\\gexec
""")
        tables = sql(where, "select count(*) from pg_tables where schemaname not in ('pg_catalog', 'information_schema')", new).strip()
        print(f"  {where[0]}/{name}: {tables} tables")


def drop_loaded(databases):
    for where, name, _ in databases:
        with contextlib.suppress(RuntimeError):
            sql(where, f"drop database if exists {quote(NEW + name)} with (force)")


def find_volumes(staging):
    here, found = b.volumes(), []
    for claim, path in json.loads((staging / "volumes.json").read_text()).items():
        unpacked = WORK / path.lstrip("/")
        if not unpacked.is_dir():
            continue  # databases are in the dumps; measurements are not in the backup
        if claim not in here:
            print(f"  skipped: files of {claim}, an application that this platform no longer has")
            continue
        found.append((claim, unpacked, here[claim]))
    if not {"forgejo/gitea-shared-storage", "rustfs/rustfs-data"} <= {claim for claim, _, _ in found}:
        raise RuntimeError("the backup has no Git repositories or no files; choose another one with SNAPSHOT=")
    return found


# --- replacing ---------------------------------------------------------------------------------

def pause_flux():
    for kind in FLUX:
        for item in b.objects(kind, "-A"):
            if not item["spec"].get("suspend"):
                patch(kind, item["metadata"]["namespace"], item["metadata"]["name"],
                      {"metadata": {"annotations": {MARK: "true"}}, "spec": {"suspend": True}})


def resume_flux():
    now = b.now()
    for kind in FLUX:
        for item in b.objects(kind, "-A"):
            if item["metadata"].get("annotations", {}).get(MARK):
                patch(kind, item["metadata"]["namespace"], item["metadata"]["name"],
                      {"metadata": {"annotations": {MARK: None, "reconcile.fluxcd.io/requestedAt": now}}, "spec": {"suspend": None}})


def workloads(namespaces):
    return [w for namespace in namespaces for w in b.objects("deployments,statefulsets", "-n", namespace)]


def stop(namespaces):
    for w in workloads(namespaces):
        if copies := w["spec"]["replicas"]:
            patch(w["kind"], w["metadata"]["namespace"], w["metadata"]["name"],
                  {"metadata": {"annotations": {COPIES: str(copies)}}, "spec": {"replicas": 0}})

    def gone():
        return not any(o["kind"] in ("ReplicaSet", "StatefulSet") and p["status"]["phase"] in ("Running", "Pending")
                       for namespace in namespaces for p in b.objects("pods", "-n", namespace) for o in p["metadata"].get("ownerReferences", []))
    wait_for("stopping the applications", gone)


def start(namespaces, kinds=("Deployment", "StatefulSet")):
    chosen = [w for w in workloads(namespaces) if w["kind"] in kinds and COPIES in w["metadata"].get("annotations", {})]
    for w in chosen:
        patch(w["kind"], w["metadata"]["namespace"], w["metadata"]["name"],
              {"metadata": {"annotations": {COPIES: None}}, "spec": {"replicas": int(w["metadata"]["annotations"][COPIES])}})
    for w in chosen:
        kubectl("-n", w["metadata"]["namespace"], "rollout", "status", f"{w['kind'].lower()}/{w['metadata']['name']}", "--timeout=10m")


def swap_databases(databases):
    for where, name, _ in databases:
        exists = sql(where, f"select 1 from pg_database where datname = {literal(name)}").strip()
        if exists:
            sql(where, f"drop database if exists {quote(OLD + name)} with (force);\n"
                       f"alter database {quote(name)} with allow_connections false;\n"
                       f"select pg_terminate_backend(pid) from pg_stat_activity where datname = {literal(name)};\n"
                       f"select pg_sleep(0.5);\n"
                       f"alter database {quote(name)} rename to {quote(OLD + name)};")
        sql(where, f"alter database {quote(NEW + name)} rename to {quote(name)};\ndrop database if exists {quote(OLD + name)} with (force);")


def replace_files(volumes, staging):
    for claim, unpacked, path in volumes:
        if len(path.parts) < 4 or not path.is_dir():
            raise RuntimeError(f"unexpected folder for {claim}: {path}")
        if claim == "forgejo/gitea-shared-storage":
            database = unpacked / "forgejo.db"
            shutil.copyfile(staging / "forgejo.db", database)
            owner = (unpacked / "git").stat()
            os.chown(database, owner.st_uid, owner.st_gid)
            database.chmod(0o660)
        b.run("find", path, "-mindepth", "1", "-delete")
        content = list(unpacked.iterdir())
        if content:
            b.run("cp", "-a", *content, path)
        print(f"  {claim}")


def replace_keys(old):
    file = SECRETS / "infisical-recovery.txt"
    theirs, mine = values(old / "infisical-recovery.txt"), values(file)
    mine.update({k: theirs[k] for k in CARRIED})
    # Written in place, so that the files keep their owner.
    file.write_text("".join(f"{k}={v}\n" for k, v in mine.items()))
    token = SECRETS / "infisical-admin-token"
    token.write_text((old / "infisical-admin-token").read_text())
    os.chown(token, file.stat().st_uid, file.stat().st_gid)
    token.chmod(0o600)

    def encoded(names):
        return {k: base64.b64encode(mine[name].encode()).decode() for k, name in names.items()}
    for name, data in (("infisical-secrets", {"ENCRYPTION_KEY": CARRIED[0], "AUTH_SECRET": CARRIED[1]}),
                       ("infisical-bootstrap-credentials", {n: n for n in CARRIED[2:]})):
        kubectl("-n", "infisical", "patch", "secret", name, "--type=merge", "--patch-file=/dev/stdin", stdin=json.dumps({"data": encoded(data)}))
    # Refuses when the cluster and .secrets/ differ.
    b.run(sys.executable, "-I", ROOT / "scripts/secrets.py", "load", stdout=subprocess.DEVNULL)


def replace_passwords():
    """The Secrets Operator copies them from Infisical; without the old ones, a new one is surely from the backup."""
    synced = [t for s in b.objects("infisicalstaticsecrets.secrets.infisical.com", "-A") for t in s["spec"]["targets"]]
    for t in synced:
        kubectl("-n", t["namespace"], "delete", "secret", t["name"], "--ignore-not-found")
    b.run(sys.executable, "-I", ROOT / "scripts/infisical-setup.py", stdout=subprocess.DEVNULL)
    start([OPERATOR])
    wait_for("copying the passwords from Infisical", lambda: all(
        kubectl("-n", t["namespace"], "get", "secret", t["name"], "--ignore-not-found", "-o", "name").strip() for t in synced))
    # PostgreSQL gets the passwords from CloudNativePG.
    for cluster in b.objects("clusters.postgresql.cnpg.io", "-A"):
        namespace, name = cluster["metadata"]["namespace"], cluster["metadata"]["name"]
        patch("clusters.postgresql.cnpg.io", namespace, name, {"metadata": {"annotations": {"platform-lab/restored-at": b.now()}}})
        for role in cluster["spec"].get("managed", {}).get("roles", []):
            data = json.loads(kubectl("-n", namespace, "get", "secret", role["passwordSecret"]["name"], "-o", "json"))["data"]
            password = base64.b64decode(data["password"]).decode()
            database = next((d["spec"]["name"] for d in b.objects("databases.postgresql.cnpg.io", "-n", namespace)
                             if d["spec"]["owner"] == role["name"]), "postgres")

            def accepted(name=role["name"], password=password, database=database, pod=cluster["status"]["currentPrimary"], namespace=namespace):
                try:
                    kubectl("-n", namespace, "exec", "-i", pod, "-c", "postgres", "--", "sh", "-c",
                            'read -r PGPASSWORD; export PGPASSWORD; exec psql -XqAt -h 127.0.0.1 -U "$1" -d "$2" -c "select 1"',
                            "sh", name, database, stdin=password + "\n")
                    return True
                except RuntimeError:
                    return False
            wait_for(f"the PostgreSQL password of {role['name']}", accepted)


def connect(staging):
    """Lets Flux deploy the projects on Forgejo again. Returns what is left to do by hand."""
    file = staging / "connections.json"
    if not file.exists():
        return ["This older backup does not know which projects on Forgejo were deployed. In the project's folder run: task connect"]
    saved = json.loads(file.read_text())
    other = saved["machine"] != os.uname().machine
    known = {n["metadata"]["name"] for n in b.objects("namespaces")}
    for namespace in saved.get("namespaces", []):
        if namespace["metadata"]["name"] not in known:
            kubectl("create", "-f", "-", stdin=json.dumps(namespace))
            known.add(namespace["metadata"]["name"])
    # Older backups do not contain the namespaces, so projects that were removed since stay away.
    gone = {i["metadata"]["namespace"] for i in saved["objects"]} - known
    for name in sorted(gone):
        print(f"  skipped: the project in {name}, which this platform no longer has")
    saved["objects"] = [i for i in saved["objects"] if i["metadata"]["namespace"] not in gone]
    # Their images do not run on another kind of processor.
    items = [i for i in saved["objects"] if not (other and i["kind"] == "Kustomization")]
    if items:
        kubectl("apply", "--server-side", "--force-conflicts", "--field-manager=platform-restore", "-f", "-",
                stdin=json.dumps({"apiVersion": "v1", "kind": "List", "items": items}))
    if other and len(items) < len(saved["objects"]):
        return [f"Your projects were built for {saved['machine']}, and this machine is {os.uname().machine}.",
                "In the project's folder run: task connect, then: task release"]
    return []


def deploy_projects():
    stamp = b.now()
    projects = [(k["metadata"]["namespace"], k["metadata"]["name"]) for k in b.objects(FLUX[0], "-A") if k["metadata"]["namespace"] != "flux-system"]

    def deployed():
        found = [k for k in b.objects(FLUX[0], "-A") if (k["metadata"]["namespace"], k["metadata"]["name"]) in projects]
        return all(k.get("status", {}).get("lastHandledReconcileAt") == stamp and
                   any(c["type"] == "Ready" and c["status"] == "True" for c in k["status"].get("conditions", [])) for k in found)
    for namespace, name in projects:
        source = next(k["spec"]["sourceRef"]["name"] for k in b.objects(FLUX[0], "-n", namespace) if k["metadata"]["name"] == name)
        for kind, item in (("gitrepositories.source.toolkit.fluxcd.io", source), (FLUX[0], name)):
            patch(kind, namespace, item, {"metadata": {"annotations": {"reconcile.fluxcd.io/requestedAt": stamp}}})
    wait_for("deploying your projects from Forgejo", deployed, 600)


def restore(options):
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(mode=0o700)
    step("Unpack the backup")
    snapshot, staging, old_secrets = unpack(options)
    volumes, databases = find_volumes(staging), find_databases(staging)
    if not (old_secrets / "infisical-admin-token").is_file() or not set(CARRIED) <= values(old_secrets / "infisical-recovery.txt").keys():
        raise RuntimeError("the backup has no keys of Infisical, so its passwords could not be read")
    step("Load its databases next to the current ones")
    repair_databases(databases)
    try:
        load_databases(databases)
    except BaseException:
        drop_loaded(databases)
        raise
    if options.check:
        drop_loaded(databases)
        print("\nThis backup can be restored here. Nothing was changed.")
        return
    try:
        if not options.yes:
            print(f"\nThis replaces ALL data of this platform by the backup of {snapshot['time'][:16].replace('T', ' ')}:"
                  "\ndatabases, Git, images, files and passwords. Newer changes are lost. The applications stop for a few minutes.")
            if input("Type restore to continue: ").strip() != "restore":
                raise RuntimeError("stopped; nothing was changed")
        if not options.without_backup:
            step("Back up what is replaced")
            b.backup()
    except BaseException:
        drop_loaded(databases)
        raise

    try:
        replace(snapshot, staging, old_secrets, volumes, databases)
    except BaseException:
        print("\nThe applications may be off and the data incomplete. When the cause is solved, run the same command again,"
              f" with: SNAPSHOT={snapshot['short_id']} -- --without-backup", file=sys.stderr)
        raise


def replace(snapshot, staging, old_secrets, volumes, databases):
    step("Stop the applications")
    namespaces = sorted({"infisical", OPERATOR} | {claim.split("/")[0] for claim, _, _ in volumes})
    pause_flux()
    stop(namespaces)
    step("Replace the data")
    swap_databases(databases)
    replace_files(volumes, staging)
    replace_keys(old_secrets)
    step("Bring back the passwords")
    start(["infisical"], ("StatefulSet",))
    start(["infisical"])
    replace_passwords()
    step("Start the applications")
    start(["rustfs", "forgejo"])
    start([n for n in namespaces if n != OPERATOR], ("StatefulSet",))
    start([n for n in namespaces if n != OPERATOR])
    # It reads its password only when it starts.
    kubectl("-n", "monitoring", "rollout", "restart", "deployment/grafana")
    kubectl("-n", "monitoring", "rollout", "status", "deployment/grafana", "--timeout=5m")
    todo = connect(staging)
    resume_flux()
    deploy_projects()
    print(f"\nThe data of {snapshot['time'][:16].replace('T', ' ')} is back.", *todo, sep="\n", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="source", default=b.CONFIG["repository"])
    parser.add_argument("--password-file", default=b.PASSWORD)
    parser.add_argument("--snapshot")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--without-backup", action="store_true")
    options = parser.parse_args()
    os.umask(0o077)
    with open("/run/platform-backup.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("A backup or restore is running. Try again when it is done.")
        try:
            restore(options)
        except (RuntimeError, OSError, KeyError, KeyboardInterrupt, EOFError, subprocess.SubprocessError) as error:
            sys.exit(f"\nRestore failed: {error or type(error).__name__}")
        finally:
            shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":
    main()
