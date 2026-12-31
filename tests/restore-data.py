#!/usr/bin/env python3
"""Test data in every place where the platform keeps data. Only for disposable machines.

  restore-data.py write FILE    make it, and write down what a restore must bring back
  restore-data.py change FILE   damage all of it
  restore-data.py check FILE    is everything as it was written?
"""
import base64, contextlib, hashlib, importlib.util, json, os, pathlib, subprocess, sys, tempfile

if os.environ.get("CI") != "true":
    sys.exit("refusing to run outside CI")
sys.dont_write_bytecode = True
ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("verify", ROOT / "scripts/verify.py")
v = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v)

GIT, IMAGE = "https://git.platform.localhost", "git.platform.localhost/sample/app"
BASE = "docker.io/valkey/valkey:9.2.2-alpine@sha256:63acba13b60aa26caba528dd1db935fc635607daf043cd49f76162187059784c"
BUCKET = "/restore-test"
SYNCED = (("rustfs", "rustfs-credentials"), ("forgejo", "forgejo-admin"), ("monitoring", "grafana-admin"))


def sql(statement):
    return v.kubectl("-n", "postgres", "exec", "postgres-1", "-c", "postgres", "--", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
                     "-d", "app", "-c", "set role app", "-c", statement).strip()


def forgejo(method, path, body=None):
    login = v.secret("forgejo", "forgejo-admin")
    basic = base64.b64encode(f"{login['username']}:{login['password']}".encode()).decode()
    return v.http(method, f"{GIT}/api/v1{path}", json.dumps(body).encode() if body is not None else None,
                  {"Authorization": f"Basic {basic}", "Content-Type": "application/json"}, v.CA)


def file(method, body=b"", path=f"{BUCKET}/file"):
    keys = v.secret("rustfs", "rustfs-credentials")
    with v.forward("rustfs", "svc/rustfs-svc", 9000) as host:
        return v.storage(host, (keys["RUSTFS_ACCESS_KEY"], keys["RUSTFS_SECRET_KEY"]), method, path, body)


def fingerprints():
    return {f"{ns}/{name}": hashlib.sha256(json.dumps(v.secret(ns, name), sort_keys=True).encode()).hexdigest() for ns, name in SYNCED}


def project():
    """A small project on Forgejo that Flux deploys, with its own namespace and image."""
    assert forgejo("POST", "/orgs", {"username": "sample", "visibility": "private"})[0] == 201
    assert forgejo("POST", "/orgs/sample/repos", {"name": "app", "private": True, "default_branch": "main"})[0] == 201
    login = v.secret("forgejo", "forgejo-admin")
    auth = base64.b64encode(f"{login['username']}:{login['password']}".encode()).decode()
    registry = json.dumps({"auths": {"git.platform.localhost": {"auth": auth}}})
    with tempfile.TemporaryDirectory() as folder:
        work = pathlib.Path(folder)
        (work / "auth.json").write_text(registry)

        def run(*args):
            subprocess.run(args, check=True, cwd=folder)
        run("podman", "pull", "-q", BASE)
        run("podman", "tag", BASE, f"{IMAGE}:1")
        run("podman", "push", "-q", "--authfile", "auth.json", f"{IMAGE}:1")
        restricted = {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}}
        app = {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "sample", "namespace": "sample"}, "spec": {
            "selector": {"matchLabels": {"app": "sample"}}, "template": {"metadata": {"labels": {"app": "sample"}}, "spec": {
                "automountServiceAccountToken": False, "imagePullSecrets": [{"name": "registry"}],
                "terminationGracePeriodSeconds": 1,
                "securityContext": {"runAsNonRoot": True, "runAsUser": 999, "seccompProfile": {"type": "RuntimeDefault"}},
                "containers": [{"name": "sample", "image": f"{IMAGE}:1", "imagePullPolicy": "Always", "command": ["sleep", "infinity"],
                                "securityContext": restricted, "resources": {"requests": {"memory": "16Mi"}, "limits": {"memory": "32Mi"}}}]}}}}
        (work / "code/deploy/app").mkdir(parents=True)
        (work / "code/deploy/app/app.yaml").write_text(json.dumps(app))
        git = ("git", "-C", "code", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", f"http.sslCAInfo={pathlib.Path(v.CA).resolve()}",
               "-c", f"http.extraHeader=Authorization: Basic {auth}")
        run("git", "init", "-q", "-b", "main", "code")
        run(*git, "add", "-A")
        run(*git, "commit", "-qm", "A sample")
        run(*git, "push", "-q", f"{GIT}/sample/app.git", "main")
        head = subprocess.run((*git, "rev-parse", "HEAD"), check=True, cwd=folder, capture_output=True, text=True).stdout.strip()
    meta = {"namespace": "sample"}
    role = {"name": "flux", **meta}
    v.kubectl("apply", "-f", "-", stdin=json.dumps({"apiVersion": "v1", "kind": "List", "items": [
        {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "sample", "labels": {"pod-security.kubernetes.io/enforce": "restricted"}}},
        {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "repository", **meta},
         "stringData": {"username": login["username"], "password": login["password"]}},
        {"apiVersion": "v1", "kind": "Secret", "type": "kubernetes.io/dockerconfigjson", "metadata": {"name": "registry", **meta},
         "stringData": {".dockerconfigjson": registry}},
        {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": role},
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": role, "rules": [
            {"apiGroups": ["apps"], "resources": ["deployments", "replicasets"], "verbs": ["*"]},
            {"apiGroups": [""], "resources": ["pods", "events"], "verbs": ["get", "list", "watch"]}]},
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "RoleBinding", "metadata": role,
         "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": "flux"},
         "subjects": [{"kind": "ServiceAccount", **role}]},
        {"apiVersion": "source.toolkit.fluxcd.io/v1", "kind": "GitRepository", "metadata": {"name": "sample", **meta}, "spec": {
            "interval": "1m", "url": "http://forgejo-http.forgejo.svc.cluster.local:3000/sample/app.git", "ref": {"branch": "main"},
            "secretRef": {"name": "repository"}}},
        {"apiVersion": "kustomize.toolkit.fluxcd.io/v1", "kind": "Kustomization", "metadata": {"name": "sample", **meta}, "spec": {
            "interval": "5m", "path": "./deploy/app", "prune": True, "serviceAccountName": "flux", "targetNamespace": "sample",
            "sourceRef": {"kind": "GitRepository", "name": "sample"}, "wait": True}}]}))
    v.kubectl("-n", "sample", "wait", "kustomization/sample", "--for=condition=Ready", "--timeout=180s", timeout=200)
    v.kubectl("-n", "sample", "rollout", "status", "deploy/sample", "--timeout=60s", timeout=70)
    return head


def write(target):
    head = project()
    sql("create extension if not exists pg_trgm; create table restore_test (word text primary key); insert into restore_test values ('kept')")
    assert file("PUT", path=BUCKET)[0] == 200
    assert file("PUT", b"kept")[0] == 200
    target.write_text(json.dumps({"machine": os.uname().machine, "commit": head, "passwords": fingerprints()}))
    print("test data: written")


def change(_):
    sql("drop table restore_test; create table newer (word text)")
    file("PUT", b"changed")
    assert forgejo("DELETE", "/repos/sample/app")[0] == 204
    print("test data: damaged")


def check(target):
    expected = json.loads(target.read_text())
    bad = []

    def same(what, look, wanted):
        found = None
        with contextlib.suppress(Exception):
            found = look()
        print(f"  {'PASS' if found == wanted else 'FAIL'}  {what}")
        if found != wanted:
            bad.append(what)
    same("the database row is back, owned by the application", lambda: sql(
        "select word || ' ' || pg_get_userbyid(relowner) from restore_test, pg_class where relname = 'restore_test'"), "kept app")
    same("newer database tables are gone", lambda: sql("select to_regclass('newer') is null"), "t")
    same("RustFS: the file is back", lambda: file("GET"), (200, b"kept"))
    same("Forgejo: the project is back, with the same admin login",
         lambda: json.loads(forgejo("GET", "/repos/sample/app/branches/main")[1])["commit"]["id"], expected["commit"])
    same("Infisical: every application has its old password", fingerprints, expected["passwords"])
    same("no database is left over", lambda: v.kubectl("-n", "postgres", "exec", "postgres-1", "-c", "postgres", "--", "psql", "-XqAt",
                                                       "-c", "select count(*) from pg_database where datname like 'restore_%'").strip(), "0")
    if expected["machine"] == os.uname().machine:
        same("Flux deployed the project with its image from Forgejo",
             lambda: v.kubectl("-n", "sample", "get", "deploy", "sample", "-o", "jsonpath={.status.readyReplicas}"), "1")
    else:
        same("the project for another processor waits for a new release",
             lambda: v.kubectl("-n", "sample", "get", "kustomizations.kustomize.toolkit.fluxcd.io", "-o", "name").strip(), "")
    sys.exit(f"not restored: {', '.join(bad)}" if bad else 0)


if __name__ == "__main__":
    {"write": write, "change": change, "check": check}[sys.argv[1]](pathlib.Path(sys.argv[2]))
