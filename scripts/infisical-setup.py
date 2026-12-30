#!/usr/bin/env python3
"""One-time Infisical setup, replacing the manual steps in its web UI.

Creates the admin account if needed, the platform-lab project, a read-only machine identity that only the
Secrets Operator's service account can use, and the first application secrets.
Safe to run again: existing objects and secret values are left alone.
Generated values are stored in Infisical only and are never printed. The admin
token is kept in .secrets/infisical-admin-token, not in the cluster.
"""
import base64, contextlib, json, os, pathlib, secrets, socket, subprocess, time
import urllib.error, urllib.parse, urllib.request

KUBECTL = os.environ.get("KUBECTL", "kubectl")
PROJECT, ENVIRONMENT, IDENTITY = "platform-lab", "prod", "secrets-operator"
OPERATOR_NS, OPERATOR_SA = "infisical-operator", "infisical-service-account"
TOKEN_FILE = pathlib.Path(__file__).resolve().parent.parent / ".secrets" / "infisical-admin-token"
SERVICE = "svc/infisical-infisical-standalone-infisical"


def kubectl(*args, stdin=None):
    return subprocess.run([KUBECTL, *args], input=stdin, text=True, check=True,
                          capture_output=True).stdout


def secret(namespace, name, key):
    data = json.loads(kubectl("-n", namespace, "get", "secret", name, "-o", "json"))["data"]
    return base64.b64decode(data[key]).decode()


@contextlib.contextmanager
def port_forward():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    process = subprocess.Popen([KUBECTL, "-n", "infisical", "port-forward", SERVICE, f"{port}:8080"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            with contextlib.suppress(OSError):
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            time.sleep(0.2)
        else:
            raise SystemExit("could not reach Infisical through a port-forward")
        yield f"http://127.0.0.1:{port}/api"
    finally:
        process.terminate()
        process.wait()


class Api:
    def __init__(self, base, token):
        self.base, self.token = base, token

    def __call__(self, method, path, body=None, missing_ok=False):
        request = urllib.request.Request(
            self.base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"})
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if missing_ok and error.code == 404:
                return None
            # The response holds an error message, never the values sent.
            raise SystemExit(f"{method} {path.split('?')[0]} failed: {error.code} {error.read().decode()[:400]}") from None


def admin_token(base):
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text().strip()
    # Works once, on an instance without users.
    result = Api(base, "")("POST", "/v1/admin/bootstrap", {
        "email": secret("infisical", "infisical-bootstrap-credentials", "INFISICAL_ADMIN_EMAIL"),
        "password": secret("infisical", "infisical-bootstrap-credentials", "INFISICAL_ADMIN_PASSWORD"),
        "organization": PROJECT})
    token = result["identity"]["credentials"]["token"]
    TOKEN_FILE.parent.mkdir(mode=0o700, exist_ok=True)
    with os.fdopen(os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(token + "\n")
    print("admin account: created")
    return token


def main():
    ca = secret(OPERATOR_NS, "infisical-token-reviewer-token", "ca.crt")
    reviewer = secret(OPERATOR_NS, "infisical-token-reviewer-token", "token")
    with port_forward() as base:
        api = Api(base, admin_token(base))
        org = api("GET", "/v1/identities/details")["identityDetails"]["organization"]["id"]

        project = next((p for p in api("GET", "/v1/projects")["projects"] if p["slug"] == PROJECT), None)
        if not project:
            project = api("POST", "/v1/projects", {"projectName": PROJECT, "slug": PROJECT,
                                                   "hasDeleteProtection": True})["project"]
        print(f"project {PROJECT}: ready")

        found = api("POST", "/v1/identities/search", {"search": {"name": {"$eq": IDENTITY}}})["identities"]
        if found:
            identity = found[0]["identity"]["id"]
        else:
            identity = api("POST", "/v1/identities", {"name": IDENTITY, "organizationId": org,
                                                      "role": "no-access"})["identity"]["id"]
        auth = f"/v1/auth/kubernetes-auth/identities/{identity}"
        settings = {"kubernetesHost": "https://kubernetes.default.svc.cluster.local", "caCert": ca,
                    "tokenReviewerJwt": reviewer, "verifyTlsCertificate": True,
                    "allowedNamespaces": OPERATOR_NS, "allowedNames": OPERATOR_SA, "allowedAudience": "",
                    "accessTokenTTL": 3600, "accessTokenMaxTTL": 3600}
        # Updating also refreshes the reviewer token after a cluster rebuild.
        exists = api("GET", auth, missing_ok=True) if found else None
        api("PATCH" if exists else "POST", auth, settings)
        member = f"/v1/projects/{project['id']}/memberships/identities/{identity}"
        if not (found and api("GET", member, missing_ok=True)):
            api("POST", member, {"role": "viewer"})
        print(f"identity {IDENTITY}: read-only, usable by {OPERATOR_NS}/{OPERATOR_SA} only")

        wanted = {
            "rustfs": {"RUSTFS_ACCESS_KEY": secrets.token_hex(10), "RUSTFS_SECRET_KEY": secrets.token_urlsafe(32)},
            "forgejo": {"username": "platform-admin", "password": secrets.token_urlsafe(32),
                        "email": "admin@platform-lab.local"},
            "medusa": {"JWT_SECRET": secrets.token_hex(32), "COOKIE_SECRET": secrets.token_hex(32),
                       "VALKEY_PASSWORD": secrets.token_hex(32)},
            "medusa-database": {"username": "medusa", "password": secrets.token_hex(32)},
            "medusa-storage": {"accessKey": "medusa", "secretKey": secrets.token_hex(20)},
            "convex": {"INSTANCE_SECRET": secrets.token_hex(32)},
            "convex-database": {"username": "convex", "password": secrets.token_hex(32)},
            "convex-storage": {"accessKey": "convex", "secretKey": secrets.token_hex(20)},
            "grafana": {"username": "platform-admin", "password": secrets.token_urlsafe(32)},
        }
        where = {"projectId": project["id"], "environment": ENVIRONMENT}
        query = urllib.parse.urlencode({**where, "path": "/"})
        folders = {f["name"] for f in api("GET", f"/v2/folders?{query}")["folders"]}
        for folder, values in wanted.items():
            if folder not in folders:
                api("POST", "/v2/folders", {**where, "path": "/", "name": folder})
            query = urllib.parse.urlencode({**where, "secretPath": f"/{folder}", "viewSecretValue": "false"})
            present = {s["secretKey"] for s in api("GET", f"/v4/secrets?{query}")["secrets"]}
            for key, value in values.items():
                if key not in present:
                    api("POST", f"/v4/secrets/{key}", {**where, "secretPath": f"/{folder}", "secretValue": value})
            print(f"secrets /{folder}: ready")

    kubectl("apply", "-f", "-", stdin=json.dumps({
        "apiVersion": "v1", "kind": "Secret",
        "metadata": {"name": "kubernetes-credentials", "namespace": OPERATOR_NS},
        "stringData": {"identityId": identity}}))
    print("operator credentials: stored")


if __name__ == "__main__":
    main()
