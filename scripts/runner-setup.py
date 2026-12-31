#!/usr/bin/env python3
"""Let build jobs log in to Forgejo. Safe to run again: working tokens are kept.

Stores two tokens in the cluster, and prints neither:
  keda-token           reads how many jobs wait (Forgejo's scope read:admin)
  registration-token   can add a runner, nothing else
They live in Forgejo's own database, so a restored Forgejo may need new ones.
"""
import base64, importlib.util, json, pathlib, sys

sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("verify", pathlib.Path(__file__).resolve().parent / "verify.py")
v = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v)

NAMESPACE, SECRET, TOKEN = "forgejo-runner", "forgejo-access", "keda"
JOBS, REGISTRATION = "/admin/runners/jobs", "/admin/actions/runners/registration-token"


def main():
    if v.run(v.KUBECTL, "get", "namespace", NAMESPACE).returncode:
        print("build jobs: not part of this platform yet")
        return
    login = v.secret("forgejo", "forgejo-admin")
    basic = "Basic " + base64.b64encode(f"{login['username']}:{login['password']}".encode()).decode()
    found = v.run(v.KUBECTL, "-n", NAMESPACE, "get", "secret", SECRET, "-o", "name").returncode == 0
    have = v.secret(NAMESPACE, SECRET) if found else {}
    with v.forward("forgejo", "svc/forgejo-http", 3000) as host:
        def call(method, path, authorization, body=None):
            return v.http(method, f"http://{host}/api/v1{path}", json.dumps(body).encode() if body else None,
                          {"Authorization": authorization, "Content-Type": "application/json"})

        def wanted(code, answer, what):
            if answer[0] != code:
                sys.exit(f"Forgejo did not {what}: {answer[0]}")  # its answer may hold a token
            return json.loads(answer[1] or b"null")
        registration = wanted(200, call("GET", REGISTRATION, basic), "give the registration token")["token"]
        token = have.get("keda-token", "")
        if not token or call("GET", JOBS, f"token {token}")[0] != 200:
            tokens = f"/users/{login['username']}/tokens"
            call("DELETE", f"{tokens}/{TOKEN}", basic)
            token = wanted(201, call("POST", tokens, basic, {"name": TOKEN, "scopes": ["read:admin"]}), "make a token")["sha1"]
    new = {"keda-token": token, "registration-token": registration}
    if new != have:
        v.kubectl("apply", "--server-side", "--force-conflicts", "--field-manager=platform-up", "-f", "-", stdin=json.dumps({
            "apiVersion": "v1", "kind": "Secret", "metadata": {"name": SECRET, "namespace": NAMESPACE}, "stringData": new}))
    print("build jobs: " + ("can log in to Forgejo" if new == have else "got a new login for Forgejo"))


if __name__ == "__main__":
    main()
