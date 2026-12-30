#!/usr/bin/env python3
"""The first passwords, keys and certificates of this platform. Safe to run again.

  secrets.py create   make what is missing in .secrets/
  secrets.py load     put it into the cluster, before Flux needs it

They exist only in .secrets/ and in the cluster, never in Git, so every machine can use
the same repository. All later passwords are made and kept by Infisical.
"""
import base64, json, os, pathlib, secrets, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
FOLDER = ROOT / ".secrets"
KUBECTL = os.environ.get("KUBECTL", "kubectl")
FILES = ("encryption-config.yaml", "infisical-recovery.txt", "platform-ca.key", "platform-ca.crt", "postgres-ca.key", "postgres-ca.crt")
DATABASE, SITE = "postgres-rw.infisical.svc.cluster.local:5432", "https://secrets.platform.localhost"
# These limits make a stolen key useless for other websites and for signing software.
WEBSITES = ("basicConstraints=critical,CA:TRUE", "extendedKeyUsage=serverAuth",
            "nameConstraints=critical,permitted;DNS:platform.localhost,excluded;IP:0.0.0.0/0.0.0.0,"
            "excluded;IP:0:0:0:0:0:0:0:0/0:0:0:0:0:0:0:0")


def write(name, text):
    """Complete or not at all, and readable by you only."""
    temporary = FOLDER / f".{name}.new"
    temporary.unlink(missing_ok=True)
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(text)
        os.fsync(file.fileno())
    temporary.replace(FOLDER / name)
    print(f"created .secrets/{name}")


def openssl(*args, stdin=None):
    return subprocess.run(["openssl", *args], input=stdin, text=True, check=True, capture_output=True).stdout


def key(length=32):
    return base64.b64encode(secrets.token_bytes(length)).decode()


def authority(name, title, extensions, pkcs8):
    if not (FOLDER / f"{name}.key").exists():
        if (FOLDER / f"{name}.crt").exists():
            sys.exit(f".secrets/{name}.key is missing, but its certificate is there. Restore the key from a backup.")
        private = openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout")
        write(f"{name}.key", openssl("pkcs8", "-topk8", "-nocrypt", stdin=private) if pkcs8 else private)
    if not (FOLDER / f"{name}.crt").exists():
        options = [part for text in (*extensions, "keyUsage=critical,keyCertSign,cRLSign") for part in ("-addext", text)]
        write(f"{name}.crt", openssl("req", "-x509", "-new", "-key", str(FOLDER / f"{name}.key"), "-sha256",
                                     "-days", "3650", "-subj", f"/CN={title}", *options))


def create():
    FOLDER.mkdir(mode=0o700, exist_ok=True)
    FOLDER.chmod(0o700)
    missing = [name for name in FILES if not (FOLDER / name).exists()]
    if missing and subprocess.run(["sudo", "-n", "test", "-e", "/etc/k0s/encryption-config.yaml"], check=False).returncode == 0:
        # New ones would not fit the cluster, and would hide that the old ones are lost.
        sys.exit(f"This machine has a cluster, but .secrets/ lacks {', '.join(missing)}. Restore .secrets/ from a backup.")
    if not (FOLDER / "encryption-config.yaml").exists():
        write("encryption-config.yaml", f"""apiVersion: apiserver.config.k8s.io/v1
kind: EncryptionConfiguration
resources:
  - resources:
      - secrets
    providers:
      - secretbox:
          keys:
            - name: key-1
              secret: {key()}
      - identity: {{}}
""")
    if not (FOLDER / "infisical-recovery.txt").exists():
        write("infisical-recovery.txt", "".join(f"{name}={value}\n" for name, value in {
            "INFISICAL_ADMIN_EMAIL": os.environ.get("INFISICAL_ADMIN_EMAIL", "admin@platform-lab.local"),
            "INFISICAL_ADMIN_PASSWORD": key(), "INFISICAL_ENCRYPTION_KEY": key(), "INFISICAL_AUTH_SECRET": key(),
            "POSTGRES_USER": "infisical", "POSTGRES_PASSWORD": secrets.token_hex(32), "POSTGRES_DB": "infisical",
            "VALKEY_PASSWORD": secrets.token_hex(32)}.items()))
    authority("platform-ca", "Platform Lab Root CA", WEBSITES, pkcs8=True)
    # CloudNativePG reads the older key format only.
    authority("postgres-ca", "Platform Lab PostgreSQL CA", ("basicConstraints=critical,CA:TRUE,pathlen:0",), pkcs8=False)


def objects():
    text = {name: (FOLDER / name).read_text() for name in ("platform-ca.key", "platform-ca.crt", "postgres-ca.key", "postgres-ca.crt")}
    v = dict(line.split("=", 1) for line in (FOLDER / "infisical-recovery.txt").read_text().splitlines())

    def item(kind, namespace, name, data, **more):
        return {"apiVersion": "v1", "kind": kind, "data": data, **more, "metadata": {
            "name": name, "namespace": namespace, "labels": {"app.kubernetes.io/managed-by": "platform-up"},
            # Flux never deletes these, not even when an older version of Git contained them.
            "annotations": {"kustomize.toolkit.fluxcd.io/prune": "disabled"}}}

    def secret(namespace, name, data, kind="Opaque"):
        return item("Secret", namespace, name, {k: base64.b64encode(value.encode()).decode() for k, value in data.items()}, type=kind)

    return [
        secret("infisical", "infisical-secrets", {
            "ENCRYPTION_KEY": v["INFISICAL_ENCRYPTION_KEY"], "AUTH_SECRET": v["INFISICAL_AUTH_SECRET"], "SITE_URL": SITE,
            "DB_CONNECTION_URI": f"postgresql://infisical:{v['POSTGRES_PASSWORD']}@{DATABASE}/infisical?sslmode=verify-full",
            "REDIS_URL": f"redis://:{v['VALKEY_PASSWORD']}@valkey.infisical.svc.cluster.local:6379"}),
        secret("infisical", "infisical-postgres", {"username": "infisical", "password": v["POSTGRES_PASSWORD"]}, "kubernetes.io/basic-auth"),
        secret("infisical", "infisical-valkey", {"VALKEY_PASSWORD": v["VALKEY_PASSWORD"]}),
        secret("infisical", "infisical-bootstrap-credentials", {
            "INFISICAL_ADMIN_EMAIL": v["INFISICAL_ADMIN_EMAIL"], "INFISICAL_ADMIN_PASSWORD": v["INFISICAL_ADMIN_PASSWORD"]}),
        secret("gateway", "platform-ca", {"tls.crt": text["platform-ca.crt"], "tls.key": text["platform-ca.key"]}, "kubernetes.io/tls"),
        secret("postgres", "postgres-server-ca", {"ca.crt": text["postgres-ca.crt"], "ca.key": text["postgres-ca.key"]}),
        item("ConfigMap", "monitoring", "platform-ca", {"ca.crt": text["platform-ca.crt"]}),
        *(item("ConfigMap", namespace, "postgres-ca", {"ca.crt": text["postgres-ca.crt"]}) for namespace in ("convex", "commerce")),
    ]


def kubectl(*args, stdin=None, check=True):
    result = subprocess.run([KUBECTL, *args], input=stdin, text=True, capture_output=True, check=False)
    if check and result.returncode:
        sys.exit(f"kubectl {args[0]} failed: {result.stderr.strip()[-300:]}")
    return result


def load():
    wanted = objects()
    changed = []
    for new in wanted:
        meta = new["metadata"]
        found = kubectl("-n", meta["namespace"], "get", new["kind"], meta["name"], "--ignore-not-found", "-o", "json").stdout
        if found:
            old = json.loads(found).get("data", {})
            # SITE_URL is only an address, and Infisical gets it from Git.
            changed += [f"{meta['namespace']}/{meta['name']}" for k, value in new["data"].items() if k != "SITE_URL" and old.get(k) != value][:1]
    if changed:
        sys.exit("The cluster was made with other secrets than the ones in .secrets/, so nothing was changed. Different: "
                 + ", ".join(changed) + "\nRestore the .secrets/ that belongs to this cluster from a backup.")
    # Flux makes the namespaces too, but these must exist before it starts.
    known = {n["metadata"]["name"] for n in json.loads(kubectl("get", "namespaces", "-o", "json").stdout)["items"]}
    if {o["metadata"]["namespace"] for o in wanted} - known:
        result = kubectl("create", "-f", str(ROOT / "cluster/platform-system/namespaces.yaml"), check=False)
        problems = [line for line in result.stderr.splitlines() if "AlreadyExists" not in line]
        if problems:
            sys.exit("\n".join(problems))
    kubectl("apply", "--server-side", "--force-conflicts", "--field-manager=platform-up", "-f", "-",
            stdin=json.dumps({"apiVersion": "v1", "kind": "List", "items": wanted}))
    print("first passwords and certificates: in the cluster")


if __name__ == "__main__":
    action = {"create": create, "load": load}.get(sys.argv[1] if len(sys.argv) == 2 else "")
    if not action:
        sys.exit(__doc__)
    os.umask(0o077)
    action()
