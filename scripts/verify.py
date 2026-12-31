#!/usr/bin/env python3
"""Check that the platform works, is connected and is closed to outsiders.

PASS  tested just now        FAIL  broken, fix it
GAP   known to be missing before this is production level
Creates a temporary namespace, repository and bucket, and removes them.
Credentials are read from the cluster and never printed.
"""
import base64, contextlib, datetime, hashlib, hmac, json, os, secrets, socket, ssl, subprocess, sys, time
import urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

KUBECTL = os.environ.get("KUBECTL", "kubectl")
CONFIG = os.environ.get("KLAB_CONFIG", "k0sctl.yaml")
CA = ".secrets/platform-ca.crt"  # the platform's own certificate authority
RUN = "verify-" + secrets.token_hex(3)


def run(*args, stdin=None, timeout=60):
    return subprocess.run(args, input=stdin, text=True, capture_output=True, timeout=timeout, check=False)


def kubectl(*args, **kw):
    result = run(KUBECTL, *args, **kw)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-200:])
    return result.stdout


def items(*args):
    return json.loads(kubectl("get", *args, "-o", "json"))["items"]


def secret(namespace, name):
    data = json.loads(kubectl("-n", namespace, "get", "secret", name, "-o", "json"))["data"]
    return {k: base64.b64decode(v).decode() for k, v in data.items()}


def ready(obj):
    return any(c["type"] == "Ready" and c["status"] == "True" for c in obj.get("status", {}).get("conditions", []))


def not_ready(objects):
    return ", ".join(f"{o['kind']}/{o['metadata']['name']}" for o in objects if not ready(o))


def http(method, url, body=None, headers=None, ca=None):
    request = urllib.request.Request(url, method=method, data=body, headers=headers or {})
    context = None
    if url.startswith("https"):
        context = ssl.create_default_context(cafile=ca) if ca else ssl._create_unverified_context()
    try:
        with urllib.request.urlopen(request, timeout=20, context=context) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


@contextlib.contextmanager
def forward(namespace, service, port):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        local = s.getsockname()[1]
    process = subprocess.Popen([KUBECTL, "-n", namespace, "port-forward", service, f"{local}:{port}"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            with contextlib.suppress(OSError):
                socket.create_connection(("127.0.0.1", local), 1).close()
                break
            time.sleep(0.2)
        else:
            raise RuntimeError("port-forward did not start")
        yield f"127.0.0.1:{local}"
    finally:
        process.terminate()
        process.wait()


def check_klab():
    yield "klab accepts the configuration", run("klab", "--config", CONFIG, "cluster", "validate").returncode == 0, ""
    status = run("klab", "--config", CONFIG, "cluster", "status")
    yield "klab reports the cluster status", status.returncode == 0, status.stderr.strip()[-150:]


def stopped_by_shutdown(pod):
    """A record left by a node shutdown; its replacement is checked on its own."""
    status = pod["status"]
    return status["phase"] == "Failed" and (status.get("reason"), status.get("message")) in {
        ("NodeShutdown", "Pod was rejected: Pod was rejected as the node is shutting down."),
        ("Terminated", "Pod was terminated in response to imminent node shutdown.")}


def unhealthy_pods():
    return [p["metadata"]["name"] for p in items("pods", "-A") if p["status"]["phase"] != "Succeeded" and not stopped_by_shutdown(p)
            and not all(c["ready"] for c in p["status"].get("containerStatuses") or [{"ready": False}])]


def missing_copies():
    for kind in ("deployments", "statefulsets", "daemonsets"):
        for w in items(kind, "-A"):
            status = w["status"]
            want = status.get("desiredNumberScheduled", 0) if kind == "daemonsets" else w["spec"].get("replicas", 1)
            have = status.get("numberReady" if kind == "daemonsets" else "readyReplicas", 0)
            if have < want:
                yield f"{w['metadata']['name']} {have}/{want} ready"


def check_cluster():
    nodes = items("nodes")
    yield "every node is Ready", bool(nodes) and all(map(ready, nodes)), ""
    info = nodes[0]["status"]["nodeInfo"]
    yield "k0s and CRI-O run the node", "k0s" in info["kubeletVersion"] and "cri-o" in info["containerRuntimeVersion"], \
        f"{info['kubeletVersion']}, {info['containerRuntimeVersion']}"
    gpus = [n for n in nodes if n["metadata"]["labels"].get("nvidia.com/gpu.present") == "true"]
    if gpus:
        yield "GPU is offered to containers", all(int(n["status"]["allocatable"].get("nvidia.com/gpu", 0)) for n in gpus), ""
    health = run(KUBECTL, "-n", "kube-system", "exec", "ds/cilium", "-c", "cilium-agent", "--", "cilium-dbg", "status", "--brief")
    yield "Cilium networking is healthy", health.stdout.strip() == "OK", health.stdout.strip()[-100:]
    # After a change, a pod may need a moment: metrics-server, for example, first collects new measurements.
    for attempt in range(10):
        bad = [*unhealthy_pods(), *missing_copies()]
        if not bad:
            break
        if attempt < 9:
            time.sleep(10)
    yield "every pod is healthy", not bad, ", ".join(bad)


def check_flux():
    for what, kinds in (("Flux can read the Git repository", "gitrepositories.source.toolkit.fluxcd.io"),
                        ("Flux applied every layer", "kustomizations.kustomize.toolkit.fluxcd.io"),
                        ("every Helm release is installed", "helmreleases.helm.toolkit.fluxcd.io")):
        found = items(kinds, "-A")
        yield what, bool(found) and not not_ready(found), not_ready(found)


def check_exposure():
    address = items("nodes")[0]["status"]["addresses"][0]["address"]
    yield "Kubernetes API refuses visitors without a login", http("GET", f"https://{address}:6443/api")[0] == 401, ""
    yield "kubelet refuses visitors without a login", http("GET", f"https://{address}:10250/pods")[0] == 401, ""
    opened = []
    for port in (9962, 9963, 9964, 9965):
        with contextlib.suppress(OSError):
            socket.create_connection((address, port), 2).close()
            opened.append(str(port))
    yield "metrics ports are closed", not opened, ", ".join(opened)
    public = [s["metadata"]["name"] for s in items("services", "-A") if s["spec"]["type"] in ("NodePort", "LoadBalancer")]
    yield "no service is published to the network", not public, ", ".join(public)
    ssh = run("ssh", "-o", "PreferredAuthentications=none", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
              "-o", "ConnectTimeout=5", "127.0.0.1", "true").stderr
    yield "SSH accepts keys only, no passwords", "(publickey)" in ssh, ssh.strip()[-80:]


def site(name, path="/", headers=None):
    return http("GET", f"https://{name}.platform.localhost{path}", headers=headers, ca=CA)


def check_https():
    paths = {"git": "/api/healthz", "secrets": "/api/status", "storage": "/health", "grafana": "/api/health",
             "convex": "/version", "convex-dashboard": "/"}
    bad = []
    for name, path in paths.items():
        try:
            if (code := site(name, path)[0]) != 200:
                bad.append(f"{name}: {code}")
        except OSError as error:
            bad.append(f"{name}: {error}")
    yield "every website answers over HTTPS with a valid certificate", not bad, ", ".join(bad)
    address = items("nodes")[0]["status"]["addresses"][0]["address"]
    try:
        socket.create_connection((address, 443), 2).close()
        closed = False
    except OSError:
        closed = True
    yield "the websites are reachable from this computer only", closed, ""
    yield "Grafana needs a login", site("grafana", "/api/search")[0] == 401, ""


def check_monitoring():
    with forward("monitoring", "svc/victoria-metrics", 8428) as host:
        # Each source is asked once per interval, so the last answer may be from the middle of a restart.
        for attempt in range(10):
            targets = json.loads(http("GET", f"http://{host}/api/v1/targets?state=active")[1])["data"]["activeTargets"]
            down = [t["labels"]["job"] for t in targets if t["health"] != "up"]
            if targets and not down:
                break
            if attempt < 9:
                time.sleep(10)
    yield "every measurement source answers", bool(targets) and not down, ", ".join(down)
    with forward("monitoring", "svc/vmalert", 8880) as host:
        groups = json.loads(http("GET", f"http://{host}/api/v1/rules")[1])["data"]["groups"]
    rules = [r for g in groups for r in g["rules"]]
    broken = [r["name"] for r in rules if r["health"] == "err"]
    yield "every alert rule is being checked", bool(rules) and not broken, ", ".join(broken)
    with forward("monitoring", "svc/alertmanager", 9093) as host:
        alerts = json.loads(http("GET", f"http://{host}/api/v2/alerts?silenced=false")[1])
    active = [a["annotations"]["summary"] for a in alerts if a["labels"]["severity"] == "critical"]
    yield "no critical alert is active", not active, "; ".join(active)
    login = secret("monitoring", "grafana-admin")
    basic = {"Authorization": "Basic " + base64.b64encode(f"{login['username']}:{login['password']}".encode()).decode()}
    code, body = site("grafana", "/api/datasources/proxy/uid/metrics/api/v1/query?query=count(up)", basic)
    yield "Grafana shows live measurements", code == 200 and bool(json.loads(body)["data"]["result"]), str(code)


def check_windows():
    if not os.path.exists("/mnt/c/Windows"):
        return
    timer = run("systemctl", "is-active", "platform-alerts.timer").stdout.strip()
    last = run("systemctl", "show", "-P", "Result", "platform-alerts.service").stdout.strip()
    yield "alerts are being watched for Windows", (timer, last) == ("active", "success"), "run: task alerts-install"
    # The watcher succeeds as long as there is nothing to tell, so also ask Windows itself.
    # A single call may fail; the watcher tries three times too.
    answer = ""
    for _ in range(3):
        try:
            answer = subprocess.run(["/mnt/c/Windows/System32/cmd.exe", "/c", "echo ready"], cwd="/mnt/c/Windows", stdin=subprocess.DEVNULL,
                                    text=True, capture_output=True, timeout=20, check=False).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
        if answer == "ready":
            break
    yield "Windows can show alerts", answer == "ready", \
        "WSL cannot start Windows programs. Run: task alerts-install. If that does not help, in Windows: wsl --shutdown, then here: task start"


def check_secrets():
    synced = items("infisicalstaticsecrets", "-A")
    ok = [any(c["type"].endswith("LastReconcileStatus") and c["status"] == "True" for c in s["status"]["conditions"]) for s in synced]
    yield "Infisical secrets reach the applications", bool(ok) and all(ok), ""
    identity = secret("infisical-operator", "kubernetes-credentials")["identityId"]
    with forward("infisical", "svc/infisical-infisical-standalone-infisical", 8080) as host:
        def login(namespace, account):
            jwt = kubectl("-n", namespace, "create", "token", account, "--duration=10m").strip()
            return http("POST", f"http://{host}/api/v1/auth/kubernetes-auth/login",
                        json.dumps({"identityId": identity, "jwt": jwt}).encode(), {"Content-Type": "application/json"})[0]
        yield "the Secrets Operator can log in to Infisical", login("infisical-operator", "infisical-service-account") == 200, ""
        yield "other workloads cannot use its login", login("forgejo", "default") in (401, 403), ""


def check_databases():
    clusters = items("clusters.postgresql.cnpg.io", "-A")
    yield "PostgreSQL clusters are healthy", bool(clusters) and all(map(ready, clusters)), not_ready(clusters)
    primary = next(c["status"]["currentPrimary"] for c in clusters if c["metadata"]["namespace"] == "infisical")
    psql = ("-n", "infisical", "exec", primary, "-c", "postgres", "--", "psql")
    links = kubectl(*psql, "-Atc", "select distinct ssl from pg_stat_ssl join pg_stat_activity using (pid) "
                    "where usename = 'infisical'").split()
    yield "Infisical is connected to PostgreSQL, encrypted", links == ["t"], ""
    plain = run(KUBECTL, *psql, "host=postgres-rw user=infisical dbname=infisical sslmode=disable", "-wc", "select 1")
    yield "PostgreSQL refuses unencrypted connections", plain.returncode != 0 and "reject" in plain.stderr, plain.stderr.strip()[-120:]
    ping = run(KUBECTL, "-n", "infisical", "exec", "valkey-0", "--", "valkey-cli", "ping")
    yield "Valkey refuses clients without the password", "NOAUTH" in ping.stdout + ping.stderr, ""


def check_forgejo():
    login = secret("forgejo", "forgejo-admin")
    user = login["username"]
    basic = {"Authorization": "Basic " + base64.b64encode(f"{user}:{login['password']}".encode()).decode(),
             "Content-Type": "application/json"}
    with forward("forgejo", "svc/forgejo-http", 3000) as host:
        base = f"http://{host}"
        yield "Forgejo hides everything without a login", http("GET", base + "/api/v1/repos/search")[0] in (401, 403), ""
        made = http("POST", base + "/api/v1/user/repos", json.dumps({"name": RUN, "private": True}).encode(), basic)[0]
        try:
            content = json.dumps({"content": base64.b64encode(b"ok").decode(), "message": "verify"}).encode()
            wrote = http("POST", f"{base}/api/v1/repos/{user}/{RUN}/contents/file", content, basic)[0]
            yield "Forgejo stores a Git commit", (made, wrote) == (201, 201), f"{made} {wrote}"
            token = json.loads(http("GET", base + "/v2/token?service=container_registry&scope=*", headers=basic)[1])["token"]
            auth = {"Authorization": f"Bearer {token}"}
            digest = "sha256:" + hashlib.sha256(b"{}").hexdigest()
            kind = "application/vnd.oci.image.manifest.v1+json"
            manifest = json.dumps({"schemaVersion": 2, "mediaType": kind, "layers": [], "config": {
                "mediaType": "application/vnd.oci.image.config.v1+json", "digest": digest, "size": 2}}).encode()
            image = f"{base}/v2/{user}/{RUN}"
            http("POST", f"{image}/blobs/uploads/?digest={digest}", b"{}", {**auth, "Content-Type": "application/octet-stream"})
            pushed = http("PUT", f"{image}/manifests/test", manifest, {**auth, "Content-Type": kind})[0]
            pulled = http("GET", f"{image}/manifests/test", headers={**auth, "Accept": kind})
            yield "Forgejo stores and returns a container image", pushed == 201 and pulled == (200, manifest), f"{pushed} {pulled[0]}"
            yield "Forgejo images need a login", http("GET", f"{image}/manifests/test")[0] == 401, ""
        finally:
            http("DELETE", f"{base}/api/v1/packages/{user}/container/{RUN}/test", headers=basic)
            http("DELETE", f"{base}/api/v1/repos/{user}/{RUN}", headers=basic)


def check_backends():
    psql = ("-n", "postgres", "exec", items("clusters.postgresql.cnpg.io", "-n", "postgres")[0]["status"]["currentPrimary"],
            "-c", "postgres", "--", "psql")
    bad = [d["metadata"]["name"] for d in items("databases.postgresql.cnpg.io", "-A") if not d.get("status", {}).get("applied")]
    yield "every application database exists", not bad, ", ".join(bad)
    # Convex answers from memory and closes unused connections. Only a change surely reaches the database.
    key = kubectl("-n", "convex", "exec", "deploy/convex", "-c", "convex", "--", "./generate_admin_key.sh").split()[-1]

    def setting(value):
        body = json.dumps({"changes": [{"name": RUN.upper().replace("-", "_"), "value": value}]}).encode()
        return http("POST", "https://convex.platform.localhost/api/update_environment_variables", body,
                    {"Authorization": f"Convex {key}", "Content-Type": "application/json"}, CA)[0]
    try:
        code = setting("temporary")
        links = kubectl(*psql, "-Atc", "select distinct usename, ssl from pg_stat_ssl join pg_stat_activity using (pid) "
                        "where usename in ('convex', 'medusa')").split()
        yield "Convex writes its data to PostgreSQL, encrypted", \
            code == 200 and "convex|t" in links and not any(link.endswith("|f") for link in links), f"{code} {links}"
    finally:
        setting(None)
    entered = []
    for user, database in (("medusa", "convex"), ("convex", "shop"), ("medusa", "app"), ("convex", "app")):
        # The server refuses before it asks for a password, so none is needed here.
        result = run(KUBECTL, *psql, f"host=postgres-rw user={user} dbname={database} sslmode=require", "-wc", "select 1")
        if "reject" not in result.stderr:
            entered.append(f"{user} in {database}")
    yield "an application cannot open another application's database", not entered, ", ".join(entered)
    ping = run(KUBECTL, "-n", "commerce", "exec", "valkey-0", "--", "valkey-cli", "ping")
    yield "Medusa's Valkey refuses clients without the password", "NOAUTH" in ping.stdout + ping.stderr, ""
    yield "Convex refuses changes without the admin key", \
        http("GET", "https://convex.platform.localhost/api/v1/list_environment_variables", ca=CA)[0] in (400, 401, 403), ""
    shop = {d["metadata"]["name"] for d in items("deployments", "-n", "commerce")}
    if "medusa" in shop:
        yield "Medusa works, and its admin API needs a login", \
            (site("shop", "/health")[0], site("shop", "/admin/products")[0]) == (200, 401), ""
    if "brand-site" in shop:
        codes = [site("brands", path)[0] for path in ("/", "/api/brand", "/api/admin/products", "/api/store/products")]
        yield "the website for brands works, and reaches only the brand API", codes == [200, 401, 404, 404], str(codes)


def storage(host, keys, method, path, body=b""):
    """One signed request to RustFS."""
    stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
    digest, scope = hashlib.sha256(body).hexdigest(), f"{stamp[:8]}/us-east-1/s3/aws4_request"
    names = "host;x-amz-content-sha256;x-amz-date"
    canonical = f"{method}\n{path}\n\nhost:{host}\nx-amz-content-sha256:{digest}\nx-amz-date:{stamp}\n\n{names}\n{digest}"
    key = ("AWS4" + keys[1]).encode()
    for part in scope.split("/"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    text = f"AWS4-HMAC-SHA256\n{stamp}\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}"
    signature = hmac.new(key, text.encode(), hashlib.sha256).hexdigest()
    return http(method, f"http://{host}{path}", body or None, {
        "x-amz-date": stamp, "x-amz-content-sha256": digest, "Content-Type": "application/octet-stream",
        "Authorization": f"AWS4-HMAC-SHA256 Credential={keys[0]}/{scope}, "
                         f"SignedHeaders={names}, Signature={signature}"})


def check_rustfs():
    root = secret("rustfs", "rustfs-credentials")
    root = (root["RUSTFS_ACCESS_KEY"], root["RUSTFS_SECRET_KEY"])
    medusa = secret("rustfs", "medusa-storage")
    medusa = (medusa["accessKey"], medusa["secretKey"])
    with forward("rustfs", "svc/rustfs-svc", 9000) as host:
        def s3(method, path, body=b"", keys=root):
            return storage(host, keys, method, path, body)
        data = os.urandom(1_000_000)
        try:
            s3("PUT", f"/{RUN}")
            s3("PUT", f"/{RUN}/file", data)
            yield "RustFS returns an uploaded file unchanged", s3("GET", f"/{RUN}/file") == (200, data), ""
            yield "RustFS files need a login", http("GET", f"http://{host}/{RUN}/file")[0] == 403, ""
            yield "an application's storage key opens only its own buckets", s3("GET", f"/{RUN}/file", keys=medusa)[0] == 403, ""
            for folder in ("public", "private"):
                s3("PUT", f"/shop-dev-files/{folder}/{RUN}", b"x", medusa)
            seen = [http("GET", f"http://{host}/shop-dev-files/{folder}/{RUN}")[0] for folder in ("public", "private")]
            yield "visitors see the public shop files and not the private ones", seen == [200, 403], str(seen)
        finally:
            for folder in ("public", "private"):
                s3("DELETE", f"/shop-dev-files/{folder}/{RUN}", keys=medusa)
            s3("DELETE", f"/{RUN}/file")
            s3("DELETE", f"/{RUN}")


def backup_status():
    try:
        with open("/var/lib/platform-backup/status.json") as file:
            return json.load(file)
    except FileNotFoundError:
        return {}


def check_backups():
    status = backup_status()
    last = run("systemctl", "show", "-P", "Result", "platform-backup.service").stdout.strip()

    def age(stamp):
        if not stamp:
            return float("inf")
        return (datetime.datetime.now(datetime.UTC) - datetime.datetime.fromisoformat(stamp)).total_seconds() / 3600
    # Allows for a computer that is off at night.
    yield "a backup was made in the last 24 hours", last == "success" and age(status.get("backup")) < 24, "run: task backup"
    if "copy" in status:
        yield "a second copy was made in the last 24 hours", age(status["copy"]) < 24, "run: task backup"
    yield "a restore was tested in the last 14 days", age(status.get("restore_test", {}).get("time")) < 336, "run: task backup-test"


def check_isolation():
    image = json.loads(kubectl("-n", "infisical", "get", "pod", "valkey-0", "-o", "json"))["spec"]["containers"][0]["image"]
    safe = {"allowPrivilegeEscalation": False, "runAsNonRoot": True, "runAsUser": 1000,
            "capabilities": {"drop": ["ALL"]}, "seccompProfile": {"type": "RuntimeDefault"}}

    def pod(name, context):
        return json.dumps({"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "namespace": RUN}, "spec": {
            "terminationGracePeriodSeconds": 0, "containers": [
                {"name": "c", "image": image, "command": ["sleep", "300"], "securityContext": context}]}})

    def reachable(targets):
        script = 'for t in "$@"; do (nc -w 3 -z ${t%:*} ${t##*:} >/dev/null 2>&1 && echo $t) & done; wait'
        return set(kubectl("-n", RUN, "exec", "probe", "--", "sh", "-c", script, "x", *targets).split())

    kubectl("create", "namespace", RUN)
    try:
        refused = run(KUBECTL, "apply", "-f", "-", stdin=pod("bad", {"privileged": True}))
        yield "privileged containers are refused", "violates PodSecurity" in refused.stderr, ""
        kubectl("apply", "-f", "-", stdin=pod("probe", safe))
        kubectl("-n", RUN, "wait", "pod/probe", "--for=condition=Ready", "--timeout=40s")
        shared = {"postgres-rw.postgres.svc:5432", "rustfs-svc.rustfs.svc:9000"}
        private = {"postgres-rw.infisical.svc:5432", "valkey.infisical.svc:6379", "forgejo-http.forgejo.svc:3000",
                   "infisical-infisical-standalone-infisical.infisical.svc:8080", "caddy.gateway.svc:443",
                   "grafana.monitoring.svc:3000", "victoria-metrics.monitoring.svc:8428", "alertmanager.monitoring.svc:9093",
                   "valkey.commerce.svc:6379", "medusa.commerce.svc:9000", "brand-site.commerce.svc:8080", "convex.convex.svc:3210", "convex-dashboard.convex.svc:6791"}
        dns = "kube-dns.kube-system.svc:53"  # proves the probe itself works
        internet, node = "github.com:443", items("nodes")[0]["status"]["addresses"][0]["address"] + ":22"
        outside = reachable({internet, node})
        got = reachable(shared | private | {dns})
        yield "a stranger's pod cannot reach any platform service", got == {dns}, ", ".join(sorted(got - {dns})) or "" if dns in got else "probe has no network"
        yield "a new application cannot reach the internet or this computer", not outside, ", ".join(sorted(outside))
        kubectl("label", "namespace", RUN, "platform-lab/postgres-client=true", "platform-lab/s3-client=true", "platform-lab/internet=true")
        for _ in range(12):  # new access takes up to half a minute
            time.sleep(3)
            got = reachable(shared | private | {internet, node})
            if got == shared | {internet}:
                break
        yield "an approved pod reaches only what it was granted", got == shared | {internet}, ", ".join(sorted(got))
    finally:
        run(KUBECTL, "delete", "namespace", RUN, "--wait=false")


def gaps():
    if len(items("nodes")) < 3:
        yield "fewer than 3 nodes: if this machine stops, everything stops"
    if "copy" not in backup_status():
        yield "backups are on the same disk as the platform; run: task backup-install COPY=/path/on/another/drive"
    yield "database restores go back to the last backup (up to 6 hours), not to any moment"
    yield "alerts appear on this computer only: nobody is told when it is off or you are away"
    yield "logs are not kept centrally: they are lost when a pod is replaced"


def collect(check):
    results = []
    try:
        for result in check():
            results.append(result)
    except Exception as error:  # a crashed check must count as a failure
        results.append((f"{check.__name__[6:]} checks could not finish", False, f"{type(error).__name__}: {error}"[:200]))
    return results


def wait(seconds=300):
    """After a start: wait for what needs longer than the pods. Twice in a row, because old results stay visible for a moment."""
    end, good = time.monotonic() + seconds, 0
    while True:
        with ThreadPoolExecutor(3) as pool:
            results = [r for found in pool.map(collect, (check_flux, check_https, check_monitoring)) for r in found]
        bad = [f"{name} ({detail})" if detail else name for name, ok, detail in results if not ok]
        good = 0 if bad else good + 1
        if good == 2:
            return
        if time.monotonic() > end:
            sys.exit("Not working yet:\n  " + "\n  ".join(bad))
        time.sleep(5)


def main():
    checks = (check_klab, check_cluster, check_flux, check_exposure, check_https, check_monitoring, check_windows, check_secrets, check_databases,
              check_backends, check_forgejo, check_rustfs, check_isolation, check_backups)
    failed = total = 0
    with ThreadPoolExecutor(5) as pool:
        for check, results in zip(checks, pool.map(collect, checks), strict=True):
            if not results:
                continue
            print(f"\n{check.__name__[6:]}")
            for name, ok, detail in results:
                total, failed = total + 1, failed + (not ok)
                print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f" ({detail})" if detail and not ok else ""))
    missing = list(gaps())
    if missing:
        print("\nnot production level yet")
    for gap in missing:
        print(f"  GAP   {gap}")
    print(f"\n{total - failed} of {total} checks passed, {len(missing)} known gaps")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    if sys.argv[1:] == ["--wait"]:
        wait()
    else:
        main()
